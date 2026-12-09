"""Unit tests for the public API (Project) and the project model."""

from __future__ import annotations

from pathlib import Path

import pytest

from nukebuild import Project
from nukebuild.configuration.validation import ensure_valid
from nukebuild.diagnostics.errors import ConfigurationError
from nukebuild.model.target import TargetKind


class TestTargetDeclarations:
    def test_single_executable_resolves_sources_sorted(self, project_root: Path):
        (project_root / "b.cpp").write_text("int x;")
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p")
        project.executable("app", sources=["*.cpp"])
        model = project._build_model(project_root)
        target = model.targets["app"]
        assert target.kind is TargetKind.EXECUTABLE
        assert [source.name for source in target.sources] == ["a.cpp", "b.cpp"]
        assert all(source.is_absolute() for source in target.sources)

    def test_recursive_glob_matches_nested_sources(self, project_root: Path):
        for relative in ("src/a.cpp", "src/deep/b.cpp", "other/c.txt"):
            path = project_root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("int x;")
        project = Project("p")
        project.static_library("core", sources=["src/**/*.cpp"])
        model = project._build_model(project_root)
        assert [source.name for source in model.targets["core"].sources] == ["a.cpp", "b.cpp"]

    def test_explicit_missing_source_is_an_error(self, project_root: Path):
        project = Project("p")
        project.executable("app", sources=["nope.cpp"])
        with pytest.raises(ConfigurationError, match="source file not found: 'nope.cpp'"):
            project._build_model(project_root)

    def test_pattern_with_no_matches_is_an_error(self, project_root: Path):
        project = Project("p")
        project.executable("app", sources=["missing/**/*.cpp"])
        with pytest.raises(ConfigurationError) as excinfo:
            project._build_model(project_root)
        assert "matched no files" in str(excinfo.value)
        assert "missing/**/*.cpp" in str(excinfo.value)

    def test_duplicate_target_name(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p")
        project.executable("app", sources=["a.cpp"])
        with pytest.raises(ConfigurationError, match="duplicate target name 'app'"):
            project.executable("app", sources=["a.cpp"])

    def test_invalid_target_name(self, project_root: Path):
        project = Project("p")
        with pytest.raises(ConfigurationError, match="invalid target name"):
            project.executable("9app", sources=["a.cpp"])

    def test_target_without_sources(self, project_root: Path):
        project = Project("p")
        with pytest.raises(ConfigurationError, match="no sources"):
            project.executable("app", sources=[])

    def test_include_dirs_must_exist(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p")
        project.executable("app", sources=["a.cpp"], include_dirs=["no-such-dir"])
        with pytest.raises(ConfigurationError, match="include directory not found"):
            project._build_model(project_root)

    def test_invalid_define_rejected_at_declaration(self, project_root: Path):
        project = Project("p")
        with pytest.raises(ConfigurationError, match="invalid preprocessor definition"):
            project.executable("app", sources=["a.cpp"], defines=["1BAD=2"])

    def test_define_with_expression_value_is_accepted(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p")
        project.executable("app", sources=["a.cpp"], defines=["FOO=1+2", "BAR"])
        model = project._build_model(project_root)
        assert model.targets["app"].defines == ("FOO=1+2", "BAR")

    def test_bad_cpp_standard_rejected(self, project_root: Path):
        project = Project("p")
        with pytest.raises(ConfigurationError, match="unsupported C\\+\\+ standard '42'"):
            project.executable("app", sources=["a.cpp"], cpp_standard="42")

    def test_project_level_cpp_standard_applies_to_targets(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p", cpp_standard="20")
        project.executable("app", sources=["a.cpp"])
        project.static_library("core", sources=["a.cpp"], cpp_standard="17")
        model = project._build_model(project_root)
        assert model.targets["app"].cpp_standard == "20"
        assert model.targets["core"].cpp_standard == "17"

    def test_unknown_profile_override_key(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p")
        with pytest.raises(ConfigurationError, match="unknown profile override key"):
            project.executable("app", sources=["a.cpp"], profiles={"release": {"defnes": ["X"]}})


class TestProfiles:
    def test_default_profiles_exist(self, project_root: Path):
        project = Project("p")
        model = project._build_model(project_root)
        assert "debug" in model.profiles
        assert "release" in model.profiles
        assert model.default_profile == "debug"
        assert model.profiles["debug"].optimization == "none"
        assert model.profiles["debug"].debug_info is True
        assert model.profiles["release"].optimization == "speed"
        assert model.profiles["release"].debug_info is False

    def test_partial_override_keeps_base_values(self, project_root: Path):
        project = Project("p")
        project.profile("release", defines=["EXTRA=1"])
        model = project._build_model(project_root)
        release = model.profiles["release"]
        assert release.optimization == "speed"  # kept from the base profile
        assert release.defines == ("EXTRA=1",)

    def test_new_profile_gets_sensible_defaults(self, project_root: Path):
        project = Project("p")
        project.profile("asan", compile_options=["-fsanitize=address"])
        model = project._build_model(project_root)
        asan = model.profiles["asan"]
        assert asan.optimization is None
        assert asan.compile_options == ("-fsanitize=address",)

    def test_unknown_optimization_rejected(self, project_root: Path):
        project = Project("p")
        with pytest.raises(ConfigurationError, match="unknown optimization level 'turbo'"):
            project.profile("custom", optimization="turbo")

    def test_unknown_default_profile_rejected(self, project_root: Path):
        project = Project("p", default_profile="relase")  # typo
        with pytest.raises(ConfigurationError, match="default profile 'relase' is not defined"):
            project._build_model(project_root)

    def test_effective_defines_merge_target_profile_override(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p")
        project.profile("release", defines=["NDEBUG"])
        project.static_library(
            "core",
            sources=["a.cpp"],
            defines=["CORE=1"],
            profiles={"release": {"defines": ["CORE_FAST=1"]}},
        )
        model = project._build_model(project_root)
        target = model.targets["core"]
        release = model.profiles["release"]
        assert target.effective_defines(release) == ("CORE=1", "NDEBUG", "CORE_FAST=1")
        debug = model.profiles["debug"]
        assert target.effective_defines(debug) == ("CORE=1",)


class TestProjectSettings:
    def test_invalid_project_name(self, project_root: Path):
        with pytest.raises(ConfigurationError, match="invalid project name 'my project'"):
            Project("my project")

    @pytest.mark.parametrize(
        "build_dir",
        [
            pytest.param("/tmp/Build", id="posix-absolute"),
            pytest.param(r"C:\Build", id="windows-drive-absolute-backslash"),
            pytest.param("C:/Build", id="windows-drive-absolute-forwardslash"),
            pytest.param(r"\\server\share", id="windows-unc"),
            pytest.param(r"\Build", id="windows-rooted-no-drive"),
            pytest.param("C:Build", id="windows-drive-relative"),
            pytest.param("../Build", id="traversal-forwardslash"),
            pytest.param(r"..\Build", id="traversal-backslash"),
            pytest.param("foo/../../Build", id="traversal-nested-forwardslash"),
            pytest.param(r"foo\..\..\Build", id="traversal-nested-backslash"),
            pytest.param(r"foo/..\Build", id="traversal-mixed-separators"),
        ],
    )
    def test_unsafe_build_dir_rejected(self, project_root: Path, build_dir: str):
        with pytest.raises(ConfigurationError, match="build_dir must be a relative path"):
            Project("p", build_dir=build_dir)

    @pytest.mark.parametrize(
        "build_dir",
        [
            "Build",
            "out/build",
            r"out\build",
            "a/b/c",
            "CMakeFiles/generated",
        ],
    )
    def test_valid_relative_build_dir_accepted(self, project_root: Path, build_dir: str):
        project = Project("p", build_dir=build_dir)
        model = project._build_model(project_root)
        assert model.build_dir == Path(build_dir)

    def test_default_target_must_exist(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p")
        project.executable("app", sources=["a.cpp"])
        project.set_default_target("nope")
        model = project._build_model(project_root)
        with pytest.raises(ConfigurationError, match="default target 'nope' is not defined"):
            ensure_valid(model)

    def test_default_target_must_be_executable(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p")
        project.executable("app", sources=["a.cpp"])
        project.static_library("core", sources=["a.cpp"])
        project.set_default_target("core")
        model = project._build_model(project_root)
        with pytest.raises(ConfigurationError, match="not an executable"):
            ensure_valid(model)

    def test_model_defaults(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p", version="2.1.0")
        project.executable("app", sources=["a.cpp"])
        model = project._build_model(project_root)
        assert model.name == "p"
        assert model.version == "2.1.0"
        assert model.root == project_root.resolve()
        assert model.build_dir.as_posix() == "Build"
        assert model.default_run_target() == "app"
        assert model.toolchain is None  # existing projects declare no requirement

    def test_toolchain_requirement_is_declared_and_normalized(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p", toolchain="msvc")
        project.executable("app", sources=["a.cpp"])
        model = project._build_model(project_root)
        assert model.toolchain == "msvc"

    def test_invalid_toolchain_is_rejected_at_declaration_time(self, project_root: Path):
        with pytest.raises(ConfigurationError, match="invalid toolchain 'intel'"):
            Project("p", toolchain="intel")

    def test_fluent_api_returns_project(self, project_root: Path):
        (project_root / "a.cpp").write_text("int main() {}")
        project = Project("p")
        result = (
            project.executable("app", sources=["a.cpp"])
            .static_library("core", sources=["a.cpp"])
            .profile("release", defines=["NDEBUG"])
            .set_default_target("app")
        )
        assert result is project
        model = project._build_model(project_root)
        assert list(model.targets) == ["app", "core"]  # declaration order preserved


class TestObjectFileNaming:
    def test_flattened_names_are_collision_safe(self, project_root: Path):
        from nukebuild.model.layout import OutputLayout

        layout = OutputLayout(project_root, Path("Build"))
        first = layout.object_file("gcc", "debug", "app", project_root / "src" / "a.cpp", ".o")
        second = layout.object_file("gcc", "debug", "app", project_root / "src_a.cpp", ".o")
        third = layout.object_file("gcc", "debug", "app", project_root / "s" / "r" / "c.cpp", ".o")
        assert first != second
        assert first.name.endswith("src_a.cpp.o")
        assert second.name.endswith("src__a.cpp.o")
        assert len({first.name, second.name, third.name}) == 3

    def test_common_names_stay_readable(self, project_root: Path):
        from nukebuild.model.layout import OutputLayout

        layout = OutputLayout(project_root, Path("Build"))
        object_file = layout.object_file("gcc", "debug", "app", project_root / "src" / "main.cpp", ".o")
        assert object_file.name == "src_main.cpp.o"

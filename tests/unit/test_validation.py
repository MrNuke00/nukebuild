"""Unit tests for the full model audit (configuration.validation)."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

import pytest

from nukebuild import Project
from nukebuild.configuration.validation import ensure_valid, validate_project
from nukebuild.diagnostics.errors import ConfigurationError
from nukebuild.model.profile import ProfileModel
from nukebuild.model.project import ProjectModel
from nukebuild.model.target import TargetKind, TargetModel, TargetProfileOverride

FAKE_ROOT = Path("/tmp/nukebuild-does-not-matter")


def make_target(
    name: str = "app",
    kind: TargetKind = TargetKind.EXECUTABLE,
    sources: Optional[tuple] = None,
    defines: tuple = (),
    dependencies: tuple = (),
    profile_overrides: Optional[Dict[str, TargetProfileOverride]] = None,
) -> TargetModel:
    return TargetModel(
        name=name,
        kind=kind,
        sources=tuple(sources if sources is not None else (FAKE_ROOT / "a.cpp",)),
        include_dirs=(),
        defines=tuple(defines),
        compile_options=(),
        link_options=(),
        dependencies=tuple(dependencies),
        cpp_standard="17",
        profile_overrides=profile_overrides if profile_overrides is not None else {},
    )


def default_profiles(**overrides) -> Dict[str, ProfileModel]:
    profiles = {
        "debug": ProfileModel(name="debug", optimization="none", debug_info=True, debug_runtime=True),
        "release": ProfileModel(name="release", optimization="speed", debug_info=False, debug_runtime=False),
    }
    profiles.update(overrides)
    return profiles


def make_model(
    targets: Optional[Dict[str, TargetModel]] = None,
    profiles: Optional[Dict[str, ProfileModel]] = None,
    default_profile: str = "debug",
    default_target: Optional[str] = None,
    toolchain: Optional[str] = None,
) -> ProjectModel:
    if targets is None:
        targets = {"app": make_target()}
    return ProjectModel(
        name="p",
        version="1.0.0",
        root=FAKE_ROOT,
        build_dir=Path("Build"),
        targets=targets,
        profiles=profiles if profiles is not None else default_profiles(),
        default_profile=default_profile,
        default_target=default_target,
        toolchain=toolchain,
    )


class TestValidateProject:
    def test_valid_model_has_no_issues(self):
        assert validate_project(make_model()) == []

    def test_empty_sources(self):
        issues = validate_project(make_model(targets={"app": make_target(sources=())}))
        assert any("no source files" in issue for issue in issues)

    def test_unknown_dependency(self):
        issues = validate_project(make_model(targets={"app": make_target(dependencies=("ghost",))}))
        assert any("unknown dependency 'ghost'" in issue for issue in issues)

    def test_self_dependency(self):
        issues = validate_project(make_model(targets={"app": make_target(dependencies=("app",))}))
        assert any("depends on itself" in issue for issue in issues)

    def test_dependency_on_executable(self):
        targets = {
            "app": make_target(dependencies=("other",)),
            "other": make_target(name="other"),
        }
        issues = validate_project(make_model(targets=targets))
        assert any("'other' is an executable; only libraries can be depended upon" in issue for issue in issues)

    def test_invalid_target_define(self):
        issues = validate_project(make_model(targets={"app": make_target(defines=("2BAD",))}))
        assert any("invalid preprocessor definition '2BAD'" in issue for issue in issues)

    def test_invalid_profile_define(self):
        profiles = default_profiles(release=ProfileModel(name="release", defines=("2BAD",)))
        issues = validate_project(make_model(profiles=profiles))
        assert any("invalid preprocessor definition '2BAD'" in issue for issue in issues)

    def test_invalid_override_define(self):
        target = make_target(profile_overrides={"release": TargetProfileOverride(defines=("2BAD",))})
        issues = validate_project(make_model(targets={"app": target}))
        assert any("invalid definition '2BAD' in profile override 'release'" in issue for issue in issues)

    def test_missing_default_profile(self):
        issues = validate_project(make_model(default_profile="relase"))
        assert any("default profile 'relase' is not defined" in issue for issue in issues)

    def test_unknown_default_target(self):
        issues = validate_project(make_model(default_target="ghost"))
        assert any("default target 'ghost' is not defined" in issue for issue in issues)

    def test_default_target_must_be_executable(self):
        targets = {
            "app": make_target(),
            "core": make_target(name="core", kind=TargetKind.STATIC_LIBRARY),
        }
        issues = validate_project(make_model(targets=targets, default_target="core"))
        assert any("default target 'core' is not an executable" in issue for issue in issues)

    def test_empty_project_is_valid_for_initialization(self):
        issues = validate_project(make_model(targets={}))
        assert not issues

    def test_valid_toolchain_is_not_an_issue(self):
        issues = validate_project(make_model(toolchain="msvc"))
        assert not any("toolchain" in issue for issue in issues)

    def test_invalid_toolchain_is_reported(self):
        # Reaches ProjectModel directly, bypassing api.Project's own eager
        # check — this is the defense-in-depth re-check, not the primary one.
        issues = validate_project(make_model(toolchain="intel"))
        assert any("invalid toolchain 'intel'" in issue for issue in issues)

    def test_invalid_profile_name(self):
        profiles = default_profiles(**{"ba d": ProfileModel(name="ba d")})
        issues = validate_project(make_model(profiles=profiles))
        assert any("profile 'ba d': invalid name" in issue for issue in issues)

    def test_invalid_project_name_via_api(self, tmp_path: Path):
        project = Project("p")
        project.executable("app", sources=[tmp_path / "a.cpp"])
        (tmp_path / "a.cpp").write_text("int main() {}")
        model = project._build_model(tmp_path)
        assert validate_project(model) == []


class TestEnsureValid:
    def test_valid_model_passes(self):
        ensure_valid(make_model())

    def test_invalid_model_raises_with_all_issues(self):
        target = make_target(dependencies=("ghost",), defines=("2BAD",))
        with pytest.raises(ConfigurationError) as excinfo:
            ensure_valid(make_model(targets={"app": target}))
        message = str(excinfo.value)
        assert "unknown dependency 'ghost'" in message
        assert "invalid preprocessor definition '2BAD'" in message
        assert "2 problem(s)" in message

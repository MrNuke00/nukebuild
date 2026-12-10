"""End-to-end builds with the real g++ on this system.

These tests drive the real CLI (in-process) against real C++ projects and a
real compiler, covering the specification's mandatory behaviors: fresh
builds, repeated unchanged builds, source/header/option changes, Debug and
Release, compiler and linker failures, clean, rebuild, running executables,
exit codes and diagnostics.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

GCC_EXE_SUFFIX = ".exe" if os.name == "nt" else ""

from nukebuild.cli.main import main
from tests.conftest import GCC_AVAILABLE, write_project

@pytest.fixture(autouse=True)
def _select_gcc_for_gcc_integration_tests(monkeypatch):
    """These suites validate real GCC, not the host platform's default compiler."""
    from types import SimpleNamespace
    import nukebuild.toolchains.registry as registry

    monkeypatch.setattr(registry, "os", SimpleNamespace(name="posix"))


pytestmark = pytest.mark.skipif(
    not GCC_AVAILABLE, reason="these tests build with a real g++"
)

HELLO_CONFIG = """
    from nukebuild import Project

    project = Project("hello")

    project.executable("hello", sources=["src/main.cpp"], cpp_standard="17")
"""

HELLO_FILES = {
    "src/main.cpp": (
        "#include <iostream>\n"
        'int main() { std::cout << "Hello from NukeBuild!" << std::endl; return 0; }\n'
    )
}

MULTI_CONFIG = """
    from nukebuild import Project

    project = Project("multi")

    project.executable(
        "app",
        sources=["src/*.cpp"],
        include_dirs=["include"],
        defines=['APP_NAME="multi"'],
        cpp_standard="17",
    )
"""

MULTI_FILES = {
    "src/main.cpp": (
        '#include "greet.h"\n'
        "#include <iostream>\n"
        "int main() { std::cout << APP_NAME << ': ' << greeting() << std::endl; }\n"
    ),
    "src/greet.cpp": '#include "greet.h"\nstd::string greeting() { return GREETING; }\n',
    "include/greet.h": (
        "#pragma once\n"
        "#include <string>\n"
        '#include "config.h"\n'
        "std::string greeting();\n"
    ),
    "include/config.h": '#pragma once\n#define GREETING "from-headers"\n',
}


@pytest.fixture
def hello(tmp_path: Path, monkeypatch) -> Path:
    config = write_project(tmp_path / "hello", HELLO_CONFIG, HELLO_FILES)
    monkeypatch.chdir(config.parent)
    return config.parent


@pytest.fixture
def multi(tmp_path: Path, monkeypatch) -> Path:
    config = write_project(tmp_path / "multi", MULTI_CONFIG, MULTI_FILES)
    monkeypatch.chdir(config.parent)
    return config.parent


def run_program(executable: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(executable), *args], capture_output=True, text=True, timeout=30
    )


class TestSingleExecutable:
    def test_fresh_build_produces_and_runs_the_executable(self, hello: Path):
        assert main(["build"]) == 0
        executable = hello / "Build" / "nukebuild" / "gcc" / "debug" / "bin" / f"hello{GCC_EXE_SUFFIX}"
        assert executable.is_file()
        completed = run_program(executable)
        assert completed.returncode == 0
        assert "Hello from NukeBuild!" in completed.stdout

    def test_objects_and_state_live_in_the_managed_directory(self, hello: Path):
        assert main(["build"]) == 0
        managed = hello / "Build" / "nukebuild"
        assert (managed / "gcc" / "debug" / "obj" / "hello" / "src_main.cpp.o").is_file()
        assert (managed / "state.json").is_file()
        assert not (hello / "compile_commands.json").exists()

    def test_explicit_target_selection(self, hello: Path):
        assert main(["build", "hello"]) == 0
        assert main(["build", "ghost"]) == 1  # unknown target is a clear error

    def test_explicit_profile_selection(self, hello: Path):
        assert main(["build", "--profile", "release"]) == 0
        release = hello / "Build" / "nukebuild" / "gcc" / "release" / "bin" / f"hello{GCC_EXE_SUFFIX}"
        assert release.is_file()
        assert run_program(release).returncode == 0


class TestIncrementalBehavior:
    def test_unchanged_rebuild_runs_nothing(self, hello: Path, capsys):
        assert main(["build"]) == 0
        capsys.readouterr()
        assert main(["build"]) == 0
        output = capsys.readouterr().out
        assert "0 ran, 2 up-to-date" in output

    def test_source_change_rebuilds_only_that_unit(self, multi: Path, capsys):
        assert main(["build"]) == 0
        capsys.readouterr()
        # Editing one source: its TU recompiles and the link reruns (the
        # object changed); the *other* TU stays up-to-date.
        (multi / "src" / "greet.cpp").write_text(
            '#include "greet.h"\nstd::string greeting() { return "edited"; }\n'
        )
        assert main(["build"]) == 0
        output = capsys.readouterr().out
        assert "2 ran, 1 up-to-date" in output
        assert "C++ src/main.cpp" not in output  # untouched TU not recompiled
        program = run_program(multi / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}")
        assert program.returncode == 0
        assert "edited" in program.stdout

    def test_header_change_rebuilds_all_dependent_units(self, multi: Path, capsys):
        assert main(["build"]) == 0
        first_output = run_program(multi / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}").stdout
        assert "from-headers" in first_output
        capsys.readouterr()
        (multi / "include" / "config.h").write_text(
            '#pragma once\n#define GREETING "changed-header"\n'
        )
        assert main(["build"]) == 0
        assert "0 up-to-date" in capsys.readouterr().out
        second_output = run_program(multi / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}").stdout
        assert "changed-header" in second_output

    def test_option_change_rebuilds_the_target(self, multi: Path, capsys):
        assert main(["build"]) == 0
        capsys.readouterr()
        write_project(multi, MULTI_CONFIG.replace('"multi"', '"renamed"'), MULTI_FILES)
        assert main(["build"]) == 0
        output = capsys.readouterr().out
        assert "0 up-to-date" in output
        program_output = run_program(multi / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}").stdout
        assert "renamed" in program_output

    def test_profile_change_builds_into_its_own_directory(self, multi: Path):
        assert main(["build"]) == 0
        assert main(["build", "--profile", "release"]) == 0
        debug_obj = multi / "Build/nukebuild/gcc/debug/obj/app/src_main.cpp.o"
        release_obj = multi / "Build/nukebuild/gcc/release/obj/app/src_main.cpp.o"
        assert debug_obj.is_file() and release_obj.is_file()


class TestFailures:
    def test_compile_error_preserves_compiler_output_and_exit_code(
        self, tmp_path: Path, monkeypatch, capsys
    ):
        config = write_project(
            tmp_path / "broken",
            """
            from nukebuild import Project
            project = Project("broken")
            project.executable("bad", sources=["main.cpp"])
            """,
            {"main.cpp": "int main() { return undefined_function(); }\n"},
        )
        monkeypatch.chdir(config.parent)
        assert main(["build"]) == 1
        captured = capsys.readouterr()
        combined = captured.out + captured.err
        assert "error:" in combined  # raw g++ diagnostic preserved verbatim
        assert "compile failed" in combined
        assert not (config.parent / f"Build/nukebuild/gcc/debug/bin/bad{GCC_EXE_SUFFIX}").exists()

    def test_link_error_preserves_linker_output_and_exit_code(
        self, tmp_path: Path, monkeypatch, capsys
    ):
        config = write_project(
            tmp_path / "linkfail",
            """
            from nukebuild import Project
            project = Project("linkfail")
            project.executable("app", sources=["main.cpp"])
            """,
            {"main.cpp": "int missing(); int main() { return missing(); }\n"},
        )
        monkeypatch.chdir(config.parent)
        assert main(["build"]) == 1
        combined = capsys.readouterr()
        text = combined.out + combined.err
        assert "undefined reference" in text or "LNK2019" in text  # GCC/MinGW or MSVC linker diagnostic
        assert "link failed" in text

    def test_unavailable_toolchain_is_a_clear_error(self, hello: Path, capsys):
        from nukebuild.toolchains.clang_cl import ClangClToolchain
        from nukebuild.diagnostics.errors import ToolchainError

        try:
            ClangClToolchain()
        except ToolchainError:
            assert main(["build", "--toolchain", "clang-cl"]) == 1
            assert "not available" in capsys.readouterr().err
        else:
            pytest.skip("clang-cl is installed; its platform prerequisites are tested separately")

    def test_invalid_configuration_exits_1(self, tmp_path: Path, monkeypatch, capsys):
        config = write_project(
            tmp_path / "invalid",
            """
            from nukebuild import Project
            project = Project("invalid")
            project.executable("app", sources=["nope.cpp"])
            """,
        )
        monkeypatch.chdir(config.parent)
        assert main(["build"]) == 1
        assert "source file not found" in capsys.readouterr().err


class TestCleanAndRebuild:
    def test_clean_removes_only_the_managed_directory(self, multi: Path):
        assert main(["build"]) == 0
        user_file = multi / "Build" / "user-owned.txt"
        user_file.parent.mkdir(parents=True, exist_ok=True)
        user_file.write_text("not managed by nukebuild")
        assert main(["clean"]) == 0
        assert not (multi / "Build" / "nukebuild").exists()
        assert user_file.is_file()  # never touched
        assert (multi / "src" / "main.cpp").is_file()

    def test_clean_twice_is_fine(self, hello: Path, capsys):
        assert main(["build"]) == 0
        assert main(["clean"]) == 0
        assert main(["clean"]) == 0
        assert "nothing to clean" in capsys.readouterr().out

    def test_rebuild_ignores_up_to_date_state(self, hello: Path, capsys):
        assert main(["build"]) == 0
        capsys.readouterr()
        assert main(["rebuild"]) == 0
        assert "2 ran, 0 up-to-date" in capsys.readouterr().out


class TestRunCommand:
    def test_run_builds_and_forwards_the_exit_code(self, tmp_path: Path, monkeypatch):
        config = write_project(
            tmp_path / "runner",
            """
            from nukebuild import Project
            project = Project("runner")
            project.executable("tool", sources=["main.cpp"])
            """,
            {"main.cpp": "int main() { return 42; }\n"},
        )
        monkeypatch.chdir(config.parent)
        assert main(["run"]) == 42

    def test_run_passes_arguments_to_the_program(self, tmp_path: Path, monkeypatch):
        config = write_project(
            tmp_path / "args",
            """
            from nukebuild import Project
            project = Project("args")
            project.executable("tool", sources=["main.cpp"])
            """,
            {"main.cpp": "int main(int argc, char** argv) { return argc - 1; }\n"},
        )
        monkeypatch.chdir(config.parent)
        assert main(["run", "tool", "--", "one", "two"]) == 2


class TestPathsContainingSpaces:
    def test_build_and_run_with_spaces_everywhere(self, tmp_path: Path, monkeypatch):
        root = tmp_path / "My C++ Project"
        config = write_project(
            root,
            """
            from nukebuild import Project

            project = Project("spacey")

            project.executable(
                "space_app",
                sources=["Source Files/*.cpp"],
                include_dirs=["My Includes"],
            )
            """,
            {
                "Source Files/main.cpp": (
                    '#include "shared greeting.h"\n'
                    "#include <iostream>\n"
                    'int main() { std::cout << GREETING << std::endl; return 0; }\n'
                ),
                "My Includes/shared greeting.h": (
                    '#pragma once\n#define GREETING "spaces work"\n'
                ),
            },
        )
        monkeypatch.chdir(config.parent)
        assert main(["build"]) == 0
        executable = root / "Build" / "nukebuild" / "gcc" / "debug" / "bin" / f"space_app{GCC_EXE_SUFFIX}"
        assert executable.is_file()
        assert "spaces work" in run_program(executable).stdout
        # And the second build is still a no-op (dependency files with spaces parse)
        assert main(["build"]) == 0


class TestShippedExample:
    def test_example_hello_builds_and_runs(self, tmp_path: Path, monkeypatch):
        import shutil

        example = Path(__file__).resolve().parents[2] / "examples" / "01-hello"
        target = tmp_path / "hello-example"
        shutil.copytree(example, target)
        monkeypatch.chdir(target)
        assert main(["build"]) == 0
        executable = target / "Build" / "nukebuild" / "gcc" / "debug" / "bin" / f"hello{GCC_EXE_SUFFIX}"
        assert "Hello from NukeBuild!" in run_program(executable).stdout
        assert main(["clean"]) == 0


class TestRealClangBuilds:
    """Exercise Clang's complete driver path when a real clang++ is present."""

    def test_build_run_and_incremental_with_real_clang(self, tmp_path: Path, monkeypatch, capsys):
        import os
        import shutil

        if os.name == "nt":
            pytest.skip("POSIX-style clang++ integration is currently validated on POSIX hosts")
        if not shutil.which("clang++"):
            pytest.skip("clang++ is not available on this system")
        config = write_project(tmp_path / "clang", HELLO_CONFIG, HELLO_FILES)
        monkeypatch.chdir(config.parent)

        assert main(["build", "--toolchain", "clang"]) == 0
        executable = config.parent / "Build" / "nukebuild" / "clang" / "debug" / "bin" / f"hello{GCC_EXE_SUFFIX}"
        assert executable.is_file()
        completed = run_program(executable)
        assert completed.returncode == 0
        assert "Hello from NukeBuild!" in completed.stdout

        assert main(["build", "--toolchain", "clang"]) == 0
        assert "0 ran, 2 up-to-date" in capsys.readouterr().out

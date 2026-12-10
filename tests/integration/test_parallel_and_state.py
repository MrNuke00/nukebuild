"""Parallel builds and incremental-state robustness (real g++).

Covers the specification's Phase 8 completion criteria: unchanged second
builds perform no work; header changes rebuild affected units; parallel
builds respect ordering and job limits; failures stop the build; missing or
corrupt state recovers safely.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Dict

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

PAR_CONFIG = """
    from nukebuild import Project

    project = Project("par")

    project.executable(
        "app", sources=["src/*.cpp"], include_dirs=["include"], cpp_standard="17"
    )
"""


def par_files() -> Dict[str, str]:
    files: Dict[str, str] = {
        "include/vals.h": "".join(f"int v{i}();\n" for i in range(1, 7)),
        "src/main.cpp": (
            "#include <iostream>\n"
            '#include "vals.h"\n'
            "int main() { std::cout << (v1()+v2()+v3()+v4()+v5()+v6()) << std::endl; }\n"
        ),
    }
    for i in range(1, 7):
        files[f"src/v{i}.cpp"] = (
            '#include "vals.h"\n' f"int v{i}() {{ return {i}; }}\n"
        )
    return files


@pytest.fixture
def par(tmp_path: Path, monkeypatch) -> Path:
    config = write_project(tmp_path / "par", PAR_CONFIG, par_files())
    monkeypatch.chdir(config.parent)
    return config.parent


def run_program(executable: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(executable)], capture_output=True, text=True, timeout=60)


class TestParallelBuilds:
    def test_parallel_build_produces_working_output(self, par: Path):
        assert main(["build", "-j", "4"]) == 0
        executable = par / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}"
        assert executable.is_file()
        assert "21" in run_program(executable).stdout

    def test_parallel_unchanged_rebuild_is_a_noop(self, par: Path, capsys):
        assert main(["build", "-j", "4"]) == 0
        capsys.readouterr()
        assert main(["build", "-j", "4"]) == 0
        assert "0 ran, 8 up-to-date" in capsys.readouterr().out

    def test_parallel_header_change_rebuilds_dependents(self, par: Path, capsys):
        assert main(["build", "-j", "4"]) == 0
        capsys.readouterr()
        (par / "include" / "vals.h").write_text(
            "".join(f"int v{i}();\n" for i in range(1, 7)) + "int bonus();\n"
        )
        assert main(["build", "-j", "4"]) == 0
        output = capsys.readouterr().out
        # All seven TUs include the header: all recompile.
        for index in range(1, 7):
            assert f"src/v{index}.cpp" in output
        assert "src/main.cpp" in output

    def test_parallel_failure_stops_the_build(self, tmp_path: Path, monkeypatch, capsys):
        files = par_files()
        files["src/v3.cpp"] = '#include "vals.h"\nint v3() { return undefined_name; }\n'
        config = write_project(tmp_path / "parfail", PAR_CONFIG, files)
        monkeypatch.chdir(config.parent)
        assert main(["build", "-j", "4"]) == 1
        combined = capsys.readouterr()
        assert "error:" in combined.out  # raw compiler diagnostics preserved
        assert "compile failed" in combined.err

    def test_recovered_failure_builds_cleanly(self, tmp_path: Path, monkeypatch):
        files = par_files()
        files["src/v3.cpp"] = '#include "vals.h"\nint v3() { return undefined_name; }\n'
        root = write_project(tmp_path / "parfix", PAR_CONFIG, files).parent
        monkeypatch.chdir(root)
        assert main(["build", "-j", "4"]) == 1
        (root / "src" / "v3.cpp").write_text('#include "vals.h"\nint v3() { return 3; }\n')
        assert main(["build", "-j", "4"]) == 0
        executable = root / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}"
        assert "21" in run_program(executable).stdout

    def test_single_job_is_still_supported(self, par: Path):
        assert main(["build", "-j", "1"]) == 0
        assert "21" in run_program(par / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}").stdout


class TestStateRobustness:
    def test_corrupt_state_recovers_with_a_warning(self, par: Path, capsys):
        assert main(["build"]) == 0
        state_file = par / "Build/nukebuild/state.json"
        state_file.write_text("{ this is not json")
        capsys.readouterr()
        assert main(["build"]) == 0
        output = capsys.readouterr().out
        assert "state was unreadable" in output
        assert "8 ran, 0 up-to-date" in output  # everything rebuilt, safely

    def test_missing_executable_relinks_only(self, par: Path, capsys):
        assert main(["build"]) == 0
        (par / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}").unlink()
        capsys.readouterr()
        assert main(["build"]) == 0
        assert "1 ran, 7 up-to-date" in capsys.readouterr().out
        assert (par / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}").is_file()

    def test_missing_object_recompiles_only_that_unit(self, par: Path, capsys):
        assert main(["build"]) == 0
        objects = list((par / "Build/nukebuild/gcc/debug/obj/app").glob("src_v3.cpp.o"))
        assert objects
        objects[0].unlink()
        capsys.readouterr()
        assert main(["build"]) == 0
        assert "1 ran, 7 up-to-date" in capsys.readouterr().out
        assert objects[0].is_file()

    def test_state_survives_across_profiles(self, par: Path, capsys):
        assert main(["build"]) == 0
        assert main(["build", "--profile", "release"]) == 0
        capsys.readouterr()
        # Both profiles' state coexist; each is independently fresh now.
        assert main(["build"]) == 0
        assert "0 ran, 8 up-to-date" in capsys.readouterr().out
        assert main(["build", "--profile", "release"]) == 0
        assert "0 ran, 8 up-to-date" in capsys.readouterr().out

    def test_dry_run_executes_nothing_and_reports(self, par: Path, capsys):
        assert main(["build", "--dry-run"]) == 0
        output = capsys.readouterr().out
        assert "dry run: 8 action(s) would run, 0 up-to-date" in output
        assert not (par / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}").exists()
        assert "[compile] C++ src/main.cpp" in output
        assert "[link] app" in output

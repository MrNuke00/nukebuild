"""Unit tests for the CLI surface (parsing, dispatch, exit codes)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from nukebuild.cli.main import main
from tests.conftest import write_project

SIMPLE_CONFIG = """
    from nukebuild import Project

    project = Project("clitest", version="3.1.4")

    project.static_library("core", sources=["src/core.cpp"], include_dirs=["include"])
    project.executable("app", sources=["src/main.cpp"], depends=["core"])
    project.set_default_target("app")
"""

SIMPLE_FILES = {
    "src/core.cpp": "int core() { return 1; }",
    "src/main.cpp": "int main() { return 0; }",
    "include/core.h": "#pragma once",
}


class TestVersionAndHelp:
    def test_version_flag(self, capsys):
        with pytest.raises(SystemExit) as excinfo:
            main(["--version"])
        assert excinfo.value.code == 0
        output = capsys.readouterr().out
        assert output.startswith("nukebuild ")
        import nukebuild

        assert nukebuild.__version__ in output

    def test_no_command_prints_help_and_returns_2(self, capsys):
        assert main([]) == 2
        assert "usage: nukebuild" in capsys.readouterr().out

    def test_options_work_before_and_after_the_command(self, tmp_path: Path, monkeypatch, capsys):
        config = write_project(tmp_path / "proj", SIMPLE_CONFIG, SIMPLE_FILES)
        monkeypatch.chdir(config.parent)
        assert main(["--profile", "release", "targets"]) == 0
        assert main(["targets", "--profile", "release"]) == 0
        output = capsys.readouterr().out
        assert "clitest" in output


class TestTargetsCommand:
    def test_lists_targets_without_invoking_a_compiler(self, tmp_path: Path, monkeypatch, capsys):
        config = write_project(tmp_path / "proj", SIMPLE_CONFIG, SIMPLE_FILES)
        monkeypatch.chdir(config.parent)
        assert main(["targets"]) == 0
        output = capsys.readouterr().out
        assert "clitest 3.1.4" in output
        assert "profiles: debug (default), release" in output
        assert "app (executable)" in output
        assert "depends: core" in output
        assert "core (static-library)" in output
        assert "[default]" in output

    def test_explicit_config_path(self, tmp_path: Path, monkeypatch, capsys):
        config = write_project(tmp_path / "proj", SIMPLE_CONFIG, SIMPLE_FILES)
        monkeypatch.chdir(tmp_path)  # deliberately outside the project
        assert main(["targets", "--config", str(config)]) == 0
        assert "clitest" in capsys.readouterr().out

    def test_missing_config_returns_1(self, tmp_path: Path, monkeypatch, capsys):
        monkeypatch.chdir(tmp_path)
        assert main(["targets"]) == 1
        assert "no build.py found" in capsys.readouterr().err

    def test_invalid_project_reports_all_problems(self, tmp_path: Path, monkeypatch, capsys):
        config = write_project(
            tmp_path / "proj",
            """
            from nukebuild import Project

            project = Project("broken")
            project.executable("app", sources=["src/main.cpp"], depends=["ghost"])
            """,
            {"src/main.cpp": "int main() {}"},
        )
        monkeypatch.chdir(config.parent)
        assert main(["targets"]) == 1
        error_output = capsys.readouterr().err
        assert "unknown dependency 'ghost'" in error_output

    def test_unknown_command_is_a_usage_error(self, capsys):
        with pytest.raises(SystemExit) as excinfo:
            main(["frobnicate"])
        assert excinfo.value.code == 2


class TestJobOptionValidation:
    def test_jobs_below_one_is_a_usage_error(self, capsys):
        for value in ("0", "-2"):
            with pytest.raises(SystemExit) as excinfo:
                main(["build", "--jobs", value])
            assert excinfo.value.code == 2
        assert "--jobs must be at least 1" in capsys.readouterr().err

    def test_jobs_one_is_accepted(self, tmp_path: Path, monkeypatch):
        config = write_project(tmp_path / "proj", SIMPLE_CONFIG, SIMPLE_FILES)
        monkeypatch.chdir(config.parent)
        from tests.conftest import GCC_AVAILABLE

        if not GCC_AVAILABLE:
            pytest.skip("g++ is not available on this platform")
        assert main(["build", "--jobs", "1"]) == 0


class TestRunCommandErrors:
    def test_run_with_unknown_target_is_a_clean_error(self, tmp_path: Path, monkeypatch, capsys):
        config = write_project(tmp_path / "proj", SIMPLE_CONFIG, SIMPLE_FILES)
        monkeypatch.chdir(config.parent)
        from tests.conftest import GCC_AVAILABLE

        if not GCC_AVAILABLE:
            pytest.skip("g++ is not available on this platform")
        assert main(["run", "ghost"]) == 1
        assert "unknown target 'ghost'" in capsys.readouterr().err

    def test_run_with_library_target_is_a_clean_error(self, tmp_path: Path, monkeypatch, capsys):
        config = write_project(tmp_path / "proj", SIMPLE_CONFIG, SIMPLE_FILES)
        monkeypatch.chdir(config.parent)
        from tests.conftest import GCC_AVAILABLE

        if not GCC_AVAILABLE:
            pytest.skip("g++ is not available on this platform")
        assert main(["run", "core"]) == 1
        assert "not an executable" in capsys.readouterr().err

    def test_run_without_executables_is_a_clean_error(self, tmp_path: Path, monkeypatch, capsys):
        config = write_project(
            tmp_path / "proj",
            """
            from nukebuild import Project

            project = Project("libs-only")
            project.static_library("core", sources=["a.cpp"])
            """,
            {"a.cpp": "int core() { return 1; }"},
        )
        monkeypatch.chdir(config.parent)
        assert main(["run"]) == 1
        assert "no executable target to run" in capsys.readouterr().err


class TestShippedExample:
    def test_example_project_loads(self):
        example = Path(__file__).resolve().parents[2] / "examples" / "01-hello" / "build.py"
        assert example.is_file()
        from nukebuild.configuration import load_config

        model = load_config(example)
        assert model.name == "hello"
        assert list(model.targets) == ["hello"]
        assert model.default_run_target() == "hello"


class TestModuleExecution:
    def test_python_dash_m_prints_the_version(self):
        completed = subprocess.run(
            [sys.executable, "-m", "nukebuild", "--version"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert completed.returncode == 0
        assert completed.stdout.startswith("nukebuild ")

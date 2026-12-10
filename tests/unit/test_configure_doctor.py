"""Unit tests for the configure and doctor commands."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from nukebuild.cli.main import main
from tests.conftest import requires_gcc, write_project

SIMPLE_CONFIG = """
    from nukebuild import Project

    project = Project("confproj")

    project.executable("app", sources=["src/main.cpp"])
"""

FILES = {"src/main.cpp": "int main() { return 0; }"}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return write_project(tmp_path / "proj", SIMPLE_CONFIG, FILES).parent


class TestConfigure:
    @requires_gcc
    def test_configure_resolves_and_stores_the_toolchain(self, project: Path, monkeypatch, capsys):
        monkeypatch.chdir(project)
        assert main(["configure"]) == 0
        stored = json.loads((project / "Build" / "nukebuild" / "configure.json").read_text())
        assert stored["toolchain"]
        assert stored["version"]
        output = capsys.readouterr().out
        assert "toolchain:" in output
        assert "configured confproj" in output

    @requires_gcc
    def test_configure_with_explicit_toolchain(self, project: Path, monkeypatch, capsys):
        monkeypatch.chdir(project)
        assert main(["configure", "--toolchain", "gcc"]) == 0
        stored = json.loads((project / "Build" / "nukebuild" / "configure.json").read_text())
        assert stored["toolchain"] == "gcc"

    def test_configure_with_unavailable_toolchain(self, project: Path, monkeypatch, capsys):
        if os.name == "nt":
            pytest.skip("msvc may be available on Windows")
        monkeypatch.chdir(project)
        assert main(["configure", "--toolchain", "msvc"]) == 1
        assert "not available" in capsys.readouterr().err


class TestDoctor:
    @requires_gcc
    def test_doctor_reports_environment_and_toolchains(self, project: Path, monkeypatch, capsys):
        monkeypatch.chdir(project)
        assert main(["doctor"]) == 0
        output = capsys.readouterr().out
        assert output.startswith("nukebuild ")
        assert "project: confproj 1.0.0" in output
        assert "profiles: debug (default), release" in output
        assert "toolchain gcc: available" in output
        assert "configured toolchain: none" in output

    @requires_gcc
    def test_doctor_after_configure_shows_the_selection(self, project: Path, monkeypatch, capsys):
        monkeypatch.chdir(project)
        assert main(["configure", "--toolchain", "gcc"]) == 0
        capsys.readouterr()
        assert main(["doctor"]) == 0
        assert "configured toolchain: gcc" in capsys.readouterr().out

    def test_doctor_without_a_project_still_works(self, tmp_path: Path, monkeypatch, capsys):
        monkeypatch.chdir(tmp_path)
        assert main(["doctor"]) == 0
        output = capsys.readouterr().out
        assert "project: not loadable" in output
        assert "toolchain" in output

    def test_doctor_reports_msvc_unavailable_with_reason(self, tmp_path: Path, monkeypatch, capsys):
        if os.name == "nt":
            pytest.skip("msvc may be available on Windows")
        monkeypatch.chdir(tmp_path)
        assert main(["doctor"]) == 0
        assert "toolchain msvc: unavailable" in capsys.readouterr().out

    @requires_gcc
    def test_doctor_verbose_reports_capabilities(self, project: Path, monkeypatch, capsys):
        monkeypatch.chdir(project)
        assert main(["doctor", "--verbose"]) == 0
        output = capsys.readouterr().out
        assert "toolchain gcc: available" in output
        # Capability detection: compiler path and system include directories.
        assert "compiler:" in output
        assert "system include dirs:" in output
        assert "/usr/include" in output or "include" in output


def _declaring(toolchain: str) -> str:
    return f"""
        from nukebuild import Project

        project = Project("confproj", toolchain={toolchain!r})

        project.executable("app", sources=["src/main.cpp"])
    """


class TestProjectDeclaredToolchain:
    """Project(toolchain=...) and its precedence against --toolchain and
    a stored 'configure' selection — see nukebuild/cli/commands.py::_toolchain_for.
    """

    @requires_gcc
    def test_project_declaration_is_used_without_configuring_first(self, tmp_path: Path, monkeypatch):
        project = write_project(tmp_path / "proj", _declaring("gcc"), FILES).parent
        monkeypatch.chdir(project)
        # No 'configure' has ever run — the project's own declaration alone
        # is enough to pick a toolchain and build.
        assert main(["build"]) == 0

    def test_invalid_project_toolchain_is_a_clear_configuration_error(self, tmp_path: Path, monkeypatch, capsys):
        project = write_project(tmp_path / "proj", _declaring("bogus"), FILES).parent
        monkeypatch.chdir(project)
        assert main(["targets"]) == 1
        error = capsys.readouterr().err
        assert "bogus" in error
        assert "gcc" in error  # the list of available toolchains

    @requires_gcc
    def test_doctor_reports_the_project_requirement(self, tmp_path: Path, monkeypatch, capsys):
        project = write_project(tmp_path / "proj", _declaring("gcc"), FILES).parent
        monkeypatch.chdir(project)
        assert main(["doctor"]) == 0
        assert "toolchain requirement: gcc" in capsys.readouterr().out

    def test_doctor_reports_no_requirement_for_existing_projects(self, project: Path, monkeypatch, capsys):
        # SIMPLE_CONFIG (no toolchain=) must keep behaving exactly as before.
        monkeypatch.chdir(project)
        assert main(["doctor"]) == 0
        assert "toolchain requirement: none (platform default)" in capsys.readouterr().out

    @requires_gcc
    def test_explicit_configure_selection_survives_a_later_project_change(self, tmp_path: Path, monkeypatch):
        """configure --toolchain sticks even if the project is later redeclared.

        A developer explicitly ran `configure --toolchain gcc`; the project
        is later edited to declare a different (here, unavailable) toolchain.
        The explicit choice must keep being honored until the user reconfigures.
        """
        root = tmp_path / "proj"
        project = write_project(root, SIMPLE_CONFIG, FILES).parent
        monkeypatch.chdir(project)
        assert main(["configure", "--toolchain", "gcc"]) == 0
        stored = json.loads((project / "Build" / "nukebuild" / "configure.json").read_text())
        assert stored["toolchain"] == "gcc"
        assert stored["explicit"] is True

        write_project(root, _declaring("clang"), FILES)  # the project changes its mind
        assert main(["build"]) == 0  # still builds with gcc, not the (unavailable) clang

    @requires_gcc
    def test_implicit_configure_selection_goes_stale_when_the_project_changes(self, tmp_path: Path, monkeypatch, capsys):
        """An implicit (non --toolchain) configure must not outlive the
        project declaration that produced it — the scenario this feature
        exists to fix.
        """
        root = tmp_path / "proj"
        project = write_project(root, SIMPLE_CONFIG, FILES).parent  # no toolchain= yet
        monkeypatch.chdir(project)
        assert main(["configure"]) == 0  # implicit: platform default -> gcc
        stored = json.loads((project / "Build" / "nukebuild" / "configure.json").read_text())
        expected_default = "msvc" if os.name == "nt" else "gcc"
        assert stored["toolchain"] == expected_default
        assert stored["explicit"] is False

        write_project(root, _declaring("clang"), FILES)  # the project now requires clang
        result = main(["build"])  # the stale "gcc" selection must not be reused
        if result == 0:
            suffix = ".exe" if os.name == "nt" else ""
            assert (project / "Build" / "nukebuild" / "clang" / "debug" / "bin" / f"app{suffix}").is_file()
        else:
            error = capsys.readouterr().err
            assert "clang" in error
            assert "project declares" in error

    @requires_gcc
    def test_implicit_configure_selection_still_applies_when_the_project_is_unchanged(
        self, tmp_path: Path, monkeypatch
    ):
        root = tmp_path / "proj"
        project = write_project(root, _declaring("gcc"), FILES).parent
        monkeypatch.chdir(project)
        assert main(["configure"]) == 0
        assert main(["build"]) == 0  # same declaration: not stale, reused normally

    @requires_gcc
    def test_old_configure_file_without_explicit_key_is_treated_as_implicit(self, tmp_path: Path, monkeypatch, capsys):
        """A configure.json written before this feature existed has no
        'explicit' key at all. It must be treated as implicit (the safer
        assumption) rather than silently trusted forever.
        """
        root = tmp_path / "proj"
        project = write_project(root, SIMPLE_CONFIG, FILES).parent  # no toolchain=
        monkeypatch.chdir(project)
        layout_dir = project / "Build" / "nukebuild"
        layout_dir.mkdir(parents=True)
        (layout_dir / "configure.json").write_text(json.dumps({"toolchain": "gcc"}), encoding="utf-8")

        write_project(root, _declaring("clang"), FILES)
        result = main(["build"])  # treated as stale against the new declaration
        if result == 0:
            suffix = ".exe" if os.name == "nt" else ""
            assert (project / "Build" / "nukebuild" / "clang" / "debug" / "bin" / f"app{suffix}").is_file()
        else:
            assert "clang" in capsys.readouterr().err


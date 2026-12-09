"""Unit tests for configuration discovery and loading."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from nukebuild.configuration import discover_config, load_config
from nukebuild.diagnostics.errors import ConfigurationError
from tests.conftest import write_project

SIMPLE_CONFIG = """
    from nukebuild import Project

    project = Project("testproj", version="0.2.0")

    project.executable("app", sources=["src/*.cpp"], include_dirs=["include"])
"""


def _make_simple(root: Path) -> Path:
    return write_project(
        root,
        SIMPLE_CONFIG,
        {"src/main.cpp": "int main() {}", "include/.keep": ""},
    )


class TestDiscovery:
    def test_finds_config_in_current_directory(self, tmp_path: Path):
        config = _make_simple(tmp_path)
        assert discover_config(tmp_path) == config

    def test_walks_up_to_find_config(self, tmp_path: Path):
        config = _make_simple(tmp_path)
        deep = tmp_path / "a" / "b" / "c"
        deep.mkdir(parents=True)
        assert discover_config(deep) == config

    def test_no_config_found_is_a_clear_error(self, tmp_path: Path):
        with pytest.raises(ConfigurationError) as excinfo:
            discover_config(tmp_path)
        message = str(excinfo.value)
        assert "no build.py found" in message
        assert "searched upwards from" in message


class TestLoading:
    def test_load_explicit_path(self, tmp_path: Path):
        config = _make_simple(tmp_path)
        model = load_config(config)
        assert model.name == "testproj"
        assert model.version == "0.2.0"
        assert model.root == tmp_path.resolve()
        assert list(model.targets) == ["app"]
        assert model.targets["app"].sources[0].name == "main.cpp"

    def test_sources_resolve_relative_to_config_not_cwd(self, tmp_path: Path, monkeypatch):
        config = _make_simple(tmp_path)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        model = load_config(config)
        assert model.targets["app"].sources[0].is_file()
        assert model.targets["app"].include_dirs[0] == (tmp_path / "include").resolve()

    def test_syntax_error_reports_file_and_line(self, tmp_path: Path):
        root = tmp_path / "proj"
        root.mkdir()
        (root / "build.py").write_text(
            "# first line\n"
            "def broken(:\n"
            "    pass\n"
        )
        with pytest.raises(ConfigurationError) as excinfo:
            load_config(root / "build.py")
        error = excinfo.value
        assert error.line == 2
        assert error.file is not None and error.file.endswith("build.py")
        assert "syntax error" in str(error)

    def test_runtime_error_reports_file_and_line(self, tmp_path: Path):
        root = tmp_path / "proj"
        root.mkdir()
        (root / "build.py").write_text(
            "# first\n"
            "# second\n"
            "raise ValueError('boom from config')\n"
        )
        with pytest.raises(ConfigurationError) as excinfo:
            load_config(root / "build.py")
        error = excinfo.value
        assert error.line == 3
        assert "boom from config" in str(error)
        assert "error while executing configuration" in str(error)

    def test_no_project_defined(self, tmp_path: Path):
        root = tmp_path / "proj"
        root.mkdir()
        (root / "build.py").write_text("x = 41\n")
        with pytest.raises(ConfigurationError, match="no Project defined"):
            load_config(root / "build.py")

    def test_multiple_projects_defined(self, tmp_path: Path):
        root = tmp_path / "proj"
        root.mkdir()
        (root / "build.py").write_text(
            "from nukebuild import Project\n"
            "first = Project('first')\n"
            "second = Project('second')\n"
        )
        with pytest.raises(ConfigurationError, match="multiple Project instances"):
            load_config(root / "build.py")

    def test_variable_name_is_irrelevant(self, tmp_path: Path):
        root = tmp_path / "proj"
        write_project(
            root,
            """
            from nukebuild import Project

            whatever = Project('named_by_anything')
            whatever.executable('app', sources=['a.cpp'])
            """,
            {"a.cpp": "int main() {}"},
        )
        model = load_config(root / "build.py")
        assert model.name == "named_by_anything"

    def test_execution_does_not_pollute_sys_path_or_modules(self, tmp_path: Path):
        config = _make_simple(tmp_path)
        path_before = list(sys.path)
        modules_before = set(sys.modules)
        load_config(config)
        assert sys.path == path_before
        assert set(sys.modules) == modules_before
        assert str(tmp_path) not in sys.path
        import nukebuild

        assert sys.modules["nukebuild"] is nukebuild  # config did not shadow the package

    def test_invalid_model_aggregates_all_issues(self, tmp_path: Path):
        root = tmp_path / "proj"
        root.mkdir()
        (root / "src").mkdir(exist_ok=True)
        (root / "src" / "main.cpp").write_text("int main() {}")
        (root / "build.py").write_text(
            "from nukebuild import Project\n"
            "project = Project('p')\n"
            "project.executable('app', sources=['src/*.cpp'], depends=['missing'])\n"
            "project.executable('tool', sources=['src/*.cpp'], depends=['app'])\n"
        )
        with pytest.raises(ConfigurationError) as excinfo:
            load_config(root / "build.py")
        message = str(excinfo.value)
        assert "2 problem(s)" in message
        assert "unknown dependency 'missing'" in message
        assert "'app' is an executable; only libraries can be depended upon" in message

    def test_missing_config_file(self, tmp_path: Path):
        with pytest.raises(ConfigurationError, match="configuration file not found"):
            load_config(tmp_path / "nope.py")

    def test_load_from_start_directory(self, tmp_path: Path):
        root = _make_simple(tmp_path / "proj")
        deep = tmp_path / "proj" / "src" / "deep"
        deep.mkdir()
        model = load_config(start=deep)
        assert model.name == "testproj"
        assert root.is_file()

"""Tests for project initialization and its CLI surface."""

from __future__ import annotations

from pathlib import Path

import pytest

from nukebuild.cli.init import InitOptions, create_project
from nukebuild.cli.main import main
from nukebuild.configuration import load_config
from nukebuild.diagnostics.errors import ConfigurationError


@pytest.mark.parametrize("template", ["executable", "static-library", "shared-library"])
def test_generated_project_loads_and_has_expected_target(tmp_path: Path, template: str):
    destination = create_project(
        InitOptions(name="sample-project", directory=tmp_path / "sample", template=template)
    )

    assert (destination / "build.py").is_file()
    model = load_config(destination / "build.py")
    assert model.name == "sample-project"
    assert list(model.targets) == ["sample_project"]

    target = model.targets["sample_project"]
    expected_kind = {
        "executable": "executable",
        "static-library": "static-library",
        "shared-library": "shared-library",
    }[template]
    assert target.kind.value == expected_kind


def test_executable_template_contains_a_real_entry_point(tmp_path: Path):
    destination = create_project(InitOptions("hello", tmp_path / "hello"))
    source = (destination / "src/main.cpp").read_text(encoding="utf-8")
    assert "int main()" in source
    assert "Hello from hello!" in source


def test_specific_toolchain_is_written_to_project_configuration(tmp_path: Path):
    destination = create_project(
        InitOptions("hello", tmp_path / "hello", toolchain="gcc")
    )
    model = load_config(destination / "build.py")
    assert model.toolchain == "gcc"


def test_non_empty_destination_is_never_overwritten(tmp_path: Path):
    destination = tmp_path / "existing"
    destination.mkdir()
    sentinel = destination / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="not empty"):
        create_project(InitOptions("hello", destination))

    assert sentinel.read_text(encoding="utf-8") == "keep"
    assert not (destination / "build.py").exists()


def test_invalid_project_name_is_rejected_before_writing(tmp_path: Path):
    with pytest.raises(ConfigurationError, match="invalid project name"):
        create_project(InitOptions("not valid", tmp_path / "invalid"))
    assert not (tmp_path / "invalid").exists()


def test_init_cli_non_interactive(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    result = main(
        [
            "init",
            "--no-interactive",
            "--name",
            "cli-sample",
            "--template",
            "executable",
        ]
    )
    assert result == 0
    destination = tmp_path / "cli-sample"
    assert (destination / "build.py").is_file()
    output = capsys.readouterr().out
    assert "created executable project 'cli-sample'" in output
    assert "nukebuild build" in output


def test_non_interactive_init_requires_a_name(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["init", "--no-interactive"]) == 1
    assert "--name is required" in capsys.readouterr().err


def test_init_dot_adopts_existing_cpp_sources_without_creating_starters(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "Source").mkdir()
    (tmp_path / "Include").mkdir()
    (tmp_path / "Source" / "main.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")
    (tmp_path / "Include" / "app.hpp").write_text("#pragma once\n", encoding="utf-8")
    original_source = (tmp_path / "Source" / "main.cpp").read_text(encoding="utf-8")

    result = main(["init", ".", "--no-interactive"])

    assert result == 0
    config_path = tmp_path / "build.py"
    assert config_path.is_file()
    assert not (tmp_path / "src" / "main.cpp").exists()
    assert (tmp_path / "Source" / "main.cpp").read_text(encoding="utf-8") == original_source
    model = load_config(config_path)
    assert model.targets == {}
    assert "initialized empty project" in capsys.readouterr().out


def test_init_dot_reuses_valid_existing_configuration_without_modifying_it(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "build.py"
    (tmp_path / "main.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")
    config.write_text(
        "from nukebuild import Project\n"
        "project = Project('kept')\n"
        "project.executable('app', sources=['main.cpp'])\n",
        encoding="utf-8",
    )
    before = config.read_bytes()

    result = main(["init", ".", "--no-interactive"])

    assert result == 0
    assert config.read_bytes() == before
    output = capsys.readouterr().out
    assert "using existing project 'kept'" in output
    assert "not modified" in output


def test_init_dot_allows_empty_project_without_cpp_sources(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "notes.txt").write_text("not a source file", encoding="utf-8")

    assert main(["init", ".", "--no-interactive"]) == 0
    model = load_config(tmp_path / "build.py")
    assert model.targets == {}
    assert "initialized empty project" in capsys.readouterr().out


def test_init_positional_new_directory_keeps_scaffolding_behavior(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = main(["init", "FreshApp", "--no-interactive", "--name", "FreshApp"])
    assert result == 0
    assert (tmp_path / "FreshApp" / "build.py").is_file()
    assert (tmp_path / "FreshApp" / "src" / "main.cpp").is_file()


def test_init_can_generate_zed_integration_for_empty_project(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["init", ".", "--no-interactive", "--ide", "zed"]) == 0
    assert (tmp_path / "build.py").is_file()
    tasks = tmp_path / ".zed" / "tasks.json"
    assert tasks.is_file()
    assert "NukeBuild integration" in tasks.read_text(encoding="utf-8") or "nukebuild: build" in tasks.read_text(encoding="utf-8")
    assert "generated Zed integration" in capsys.readouterr().out


def test_ide_project_file_detection_prefers_existing_workspace_files(tmp_path: Path):
    from nukebuild.ide import find_environment

    vscode_file = tmp_path / ".vscode" / "settings.json"
    vscode_file.parent.mkdir()
    vscode_file.write_text("{}", encoding="utf-8")
    assert find_environment("vscode").project_files(tmp_path) == (vscode_file,)


def test_custom_template_registration_is_extensible(tmp_path: Path):
    from nukebuild.templates import ProjectTemplate, register_template

    identifier = "test-custom-template"
    register_template(ProjectTemplate(
        identifier,
        "Test custom template",
        lambda name, toolchain: {
            "build.py": "from nukebuild import Project\nproject = Project('" + name + "')\n",
            "README.md": "Created by a test template\n",
        },
    ))
    destination = create_project(InitOptions(
        "customsample", tmp_path / "customsample", template=identifier
    ))
    assert (destination / "README.md").read_text(encoding="utf-8") == "Created by a test template\n"
    assert (destination / "build.py").is_file()

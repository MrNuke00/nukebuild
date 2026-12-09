"""Tests for the offline documentation workflow."""
from pathlib import Path

from nukebuild.cli.main import main
from nukebuild.documentation.project import render_project_markdown
from nukebuild.documentation.site import build_site, markdown_to_html
from tests.conftest import write_project

CONFIG = '''
from nukebuild import Project
project = Project("docs_sample", version="2.4")
project.static_library("core", sources=["lib/core.cpp"], include_dirs=["include"])
project.executable("app", sources=["src/main.cpp"], depends=["core"])
project.set_default_target("app")
'''
FILES = {
    "lib/core.cpp": "int core() { return 1; }",
    "src/main.cpp": "int main() { return 0; }",
    "include/core.h": "#pragma once",
}


def test_project_reference_uses_validated_model(tmp_path):
    config = write_project(tmp_path / "sample", CONFIG, FILES)
    from nukebuild.configuration import load_config
    model = load_config(config)
    text = render_project_markdown(model)
    assert "# docs_sample" in text
    assert "### app" in text
    assert "`core`" in text
    assert "src/main.cpp" in text
    assert "include" in text


def test_build_site_generates_reference_and_project_pages(tmp_path):
    config = write_project(tmp_path / "sample", CONFIG, FILES)
    from nukebuild.configuration import load_config
    model = load_config(config)
    output = build_site(model)
    assert (output / "index.html").is_file()
    assert (output / "getting-started.html").is_file()
    assert (output / "project.html").is_file()
    assert "docs_sample" in (output / "project.html").read_text(encoding="utf-8")


def test_markdown_renderer_supports_tables_code_and_headings():
    rendered = markdown_to_html("# Title\n\n| A | B |\n|---|---|\n| one | two |\n\n```cpp\nint x;\n```")
    assert '<h1 id="title">Title</h1>' in rendered
    assert "<table>" in rendered and "<td>one</td>" in rendered
    assert "int x;" in rendered


def test_cli_docs_reference_can_build_without_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["docs", "build", "--scope", "reference"]) == 0
    assert (tmp_path / "Build/nukebuild/docs/site/index.html").is_file()
    assert "documentation generated" in capsys.readouterr().out


def test_cli_docs_build_includes_project_details(tmp_path, monkeypatch, capsys):
    config = write_project(tmp_path / "sample", CONFIG, FILES)
    monkeypatch.chdir(config.parent)
    assert main(["docs", "build"]) == 0
    page = config.parent / "Build/nukebuild/docs/site/project.html"
    assert page.is_file()
    assert "docs_sample" in page.read_text(encoding="utf-8")
    capsys.readouterr()


def test_docs_status_and_clean(tmp_path, monkeypatch, capsys):
    config = write_project(tmp_path / "sample", CONFIG, FILES)
    monkeypatch.chdir(config.parent)
    assert main(["docs", "build"]) == 0
    capsys.readouterr()
    assert main(["docs", "status"]) == 0
    assert "documentation: built" in capsys.readouterr().out
    assert main(["docs", "clean"]) == 0
    assert not (config.parent / "Build/nukebuild/docs/site").exists()


def test_build_scope_removes_pages_from_previous_scope(tmp_path):
    config = write_project(tmp_path / "sample", CONFIG, FILES)
    from nukebuild.configuration import load_config
    model = load_config(config)
    output = build_site(model, scope="all")
    assert (output / "project.html").is_file()
    build_site(model, scope="reference")
    assert not (output / "project.html").exists()


def test_clean_refuses_symlinked_output(tmp_path):
    from nukebuild.documentation.site import clean_docs
    from nukebuild.model.project import ProjectModel
    # The CLI-level path is validated against the project root; this test
    # covers a final-component symlink without needing a compiler/toolchain.
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    output = root / "Build/nukebuild/docs/site"
    output.parent.mkdir(parents=True)
    try:
        output.symlink_to(outside, target_is_directory=True)
    except OSError:
        return
    model = ProjectModel(name="safe", version="1", root=root, build_dir=Path("Build"),
                         targets={}, profiles={}, default_profile="debug")
    import pytest
    with pytest.raises(ValueError, match="symbolic link"):
        clean_docs(model)

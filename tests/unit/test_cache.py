"""Tests for persistent project cache variables and global discovery storage."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nukebuild.cache import CacheStore, GlobalStorage
from nukebuild.configuration import load_config
from nukebuild.diagnostics.errors import ConfigurationError
from nukebuild.model.layout import OutputLayout
from tests.conftest import write_project


def test_cache_store_persists_typed_values(tmp_path: Path):
    path = tmp_path / "cache.json"
    first = CacheStore(path)
    assert first.define("SDK_ROOT", "", type="PATH") == ""
    assert first.define("ENABLE_FEATURE", False, help="Enable feature") is False
    first.set("SDK_ROOT", "C:/SDK")

    second = CacheStore(path)
    assert second.get("SDK_ROOT").type == "PATH"
    assert second.get("SDK_ROOT").value == "C:/SDK"
    assert second.define("ENABLE_FEATURE", True) is False


def test_cache_store_parses_cmake_style_definitions():
    assert CacheStore.parse_definition("SDL_ROOT:PATH=C:/Libraries/SDL") == (
        "SDL_ROOT", "PATH", "C:/Libraries/SDL"
    )
    assert CacheStore.parse_definition("FEATURE=ON") == ("FEATURE", None, "ON")
    with pytest.raises(ConfigurationError):
        CacheStore.parse_definition("NOT_A_DEFINITION")


def test_cache_store_bool_conversion_and_validation(tmp_path: Path):
    store = CacheStore(tmp_path / "cache.json")
    store.set("FEATURE", "ON", type="BOOL")
    assert store.get("FEATURE").value is True
    store.set("FEATURE", "OFF")
    assert store.get("FEATURE").value is False
    with pytest.raises(ConfigurationError):
        store.set("FEATURE", "maybe", type="BOOL")


def test_project_cache_variable_can_be_used_during_configuration(tmp_path: Path):
    config = write_project(
        tmp_path / "project",
        """
        from nukebuild import Project
        project = Project("cacheproject")
        sdk_root = project.cache_variable(
            "SDK_ROOT", default="", type="PATH", help="SDK installation root"
        )
        enabled = project.cache_variable("FEATURE_ENABLED", default=False)
        project.executable("app", sources=["main.cpp"], defines=[f"SDK_ROOT={sdk_root}"] if sdk_root else [])
        """,
        {"main.cpp": "int main() { return 0; }"},
    )
    model = load_config(config, cache_definitions=["SDK_ROOT:PATH=/opt/sdk", "FEATURE_ENABLED=ON"])
    assert model.name == "cacheproject"
    cache_file = OutputLayout(model.root, model.build_dir).cache_file
    data = json.loads(cache_file.read_text(encoding="utf-8"))
    assert data["entries"]["SDK_ROOT"]["value"] == "/opt/sdk"
    assert data["entries"]["FEATURE_ENABLED"]["value"] is True

    # A later load without -D reuses the saved values.
    load_config(config)
    saved = CacheStore(cache_file)
    assert saved.get("SDK_ROOT").value == "/opt/sdk"
    assert saved.get("FEATURE_ENABLED").value is True



def test_project_cache_persists_package_url_and_library_path(tmp_path: Path):
    config = write_project(
        tmp_path / "package-cache-project",
        """
        from nukebuild import Project
        project = Project("packagecache")
        package_url = project.cache_variable(
            "ENGINE_PACKAGE_URL",
            default="https://example.org/engine.zip",
            type="STRING",
        )
        engine_root = project.cache_variable(
            "ENGINE_ROOT", default="", type="PATH"
        )
        project.executable("app", sources=["main.cpp"])
        """,
        {"main.cpp": "int main() { return 0; }"},
    )
    model = load_config(
        config,
        cache_definitions=[
            "ENGINE_PACKAGE_URL:STRING=https://mirror.example.org/engine-2.zip",
            "ENGINE_ROOT:PATH=C:/Libraries/Engine",
        ],
    )
    cache_file = OutputLayout(model.root, model.build_dir).cache_file
    saved = CacheStore(cache_file)
    assert saved.get("ENGINE_PACKAGE_URL").value == "https://mirror.example.org/engine-2.zip"
    assert saved.get("ENGINE_ROOT").value == "C:/Libraries/Engine"

    # Values are available in a later process/configuration load without -D.
    load_config(config)
    reloaded = CacheStore(cache_file)
    assert reloaded.get("ENGINE_PACKAGE_URL").value == "https://mirror.example.org/engine-2.zip"
    assert reloaded.get("ENGINE_ROOT").value == "C:/Libraries/Engine"

def test_command_line_override_updates_existing_cache(tmp_path: Path):
    config = write_project(
        tmp_path / "project",
        """
        from nukebuild import Project
        project = Project("cacheoverride")
        root = project.cache_variable("LIB_ROOT", default="", type="PATH")
        project.executable("app", sources=["main.cpp"], defines=[f"LIB_ROOT={root}"] if root else [])
        """,
        {"main.cpp": "int main() { return 0; }"},
    )
    model = load_config(config, cache_definitions=["LIB_ROOT:PATH=/first/path"])
    load_config(config, cache_definitions=["LIB_ROOT:PATH=/second/path"])
    store = CacheStore(OutputLayout(model.root, model.build_dir).cache_file)
    assert store.get("LIB_ROOT").value == "/second/path"


def test_global_storage_respects_override(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("NUKEBUILD_HOME", str(tmp_path / "nukebuild-home"))
    storage = GlobalStorage()
    storage.write_toolchains({"sample": {"value": "persisted"}})
    assert GlobalStorage().read_toolchains()["sample"]["value"] == "persisted"
    assert storage.toolchains_file.parent == tmp_path / "nukebuild-home"


def test_cli_define_and_cache_management_commands(tmp_path: Path, monkeypatch, capsys):
    from nukebuild.cli.main import main

    config = write_project(
        tmp_path / "project",
        """
        from nukebuild import Project
        project = Project("cachecli")
        project.cache_variable("DEPENDENCY_ROOT", default="", type="PATH")
        project.executable("app", sources=["main.cpp"])
        """,
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    assert main(["-D", "DEPENDENCY_ROOT:PATH=/opt/dependency", "targets"]) == 0
    assert main(["cache", "get", "DEPENDENCY_ROOT"]) == 0
    assert "/opt/dependency" in capsys.readouterr().out
    assert main(["cache", "set", "DEPENDENCY_ROOT:PATH=/opt/updated"]) == 0
    assert main(["cache", "list"]) == 0
    assert "DEPENDENCY_ROOT:PATH=/opt/updated" in capsys.readouterr().out
    assert main(["cache", "unset", "DEPENDENCY_ROOT"]) == 0
    capsys.readouterr()
    # Loading the project declares it again with its configured default.
    assert main(["cache", "get", "DEPENDENCY_ROOT"]) == 0
    assert capsys.readouterr().out.strip() == ""


def test_clean_preserves_project_cache_and_configure_settings(tmp_path: Path, monkeypatch):
    from nukebuild.cli.main import main

    config = write_project(
        tmp_path / "project",
        """
        from nukebuild import Project
        project = Project("cleancache")
        project.cache_variable("DEPENDENCY_ROOT", default="/opt/dependency", type="PATH")
        project.executable("app", sources=["main.cpp"])
        """,
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    model = load_config(config)
    layout = OutputLayout(model.root, model.build_dir)
    layout.managed_root.mkdir(parents=True, exist_ok=True)
    layout.state_file.write_text("{}", encoding="utf-8")
    layout.configure_file.write_text('{"toolchain":"gcc"}', encoding="utf-8")
    assert main(["clean"]) == 0
    assert layout.cache_file.is_file()
    assert layout.configure_file.is_file()
    assert not layout.state_file.exists()


def test_msvc_discovery_is_reused_from_global_storage(tmp_path: Path, monkeypatch):
    from nukebuild.toolchains import discovery
    from tests.msvc_fakes import FakeVisualStudio

    fake_vs = FakeVisualStudio(tmp_path / "fake-vs")
    locator = fake_vs.locator
    monkeypatch.setenv("NUKEBUILD_HOME", str(tmp_path / "global-data"))
    monkeypatch.setattr(discovery, "MsvcLocator", lambda: locator)
    original_locate = locator.locate
    calls = {"locate": 0}

    def counted_locate():
        calls["locate"] += 1
        return original_locate()

    monkeypatch.setattr(locator, "locate", counted_locate)
    first = discovery.discover_msvc()
    second = discovery.discover_msvc()
    assert first.description == second.description
    assert calls["locate"] == 1

    # A forced rediscovery bypasses the global cache and refreshes it.
    third = discovery.discover_msvc(force_discovery=True)
    assert third.description == first.description
    assert calls["locate"] == 2
    assert (tmp_path / "global-data" / "toolchains.json").is_file()

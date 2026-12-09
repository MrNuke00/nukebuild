"""Packaging tests: install metadata and entry points stay consistent.

Full wheel/sdist builds run in CI (``.github/workflows/ci.yml``); these
tests validate the installed package's declared surface: the console script
entry point resolves to a callable, the version is consistent, and the
public API and py.typed marker ship with the package.
"""

from __future__ import annotations

import importlib
import importlib.metadata
from pathlib import Path

import pytest

import nukebuild


class TestInstalledPackage:
    def test_version_is_consistent_with_the_module(self):
        try:
            distribution = importlib.metadata.version("nukebuild")
        except importlib.metadata.PackageNotFoundError:
            pytest.skip("nukebuild is not installed in this environment")
        assert distribution == nukebuild.__version__

    def test_console_script_entry_point_resolves(self):
        try:
            entry_points = importlib.metadata.entry_points(group="console_scripts")
        except TypeError:  # Python 3.9: entry_points() takes no group argument
            entry_points = importlib.metadata.entry_points().get("console_scripts", [])
        ours = [ep for ep in entry_points if ep.name == "nukebuild"]
        assert ours, "the 'nukebuild' console script must be declared"
        loaded = ours[0].load()
        assert callable(loaded)

    def test_public_api_is_importable_from_the_package_root(self):
        from nukebuild import Project, __version__

        assert callable(Project)
        assert isinstance(__version__, str)

    def test_py_typed_ships_with_the_package(self):
        marker = Path(nukebuild.__file__).parent / "py.typed"
        assert marker.is_file(), "the typed-package marker must ship"

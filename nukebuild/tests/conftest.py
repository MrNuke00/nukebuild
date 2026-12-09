"""Shared test fixtures."""

from __future__ import annotations

import os
import sys
import textwrap
from pathlib import Path
from typing import Dict, Optional

import pytest


@pytest.fixture(autouse=True)
def no_developer_environment(monkeypatch):
    """Keep tests independent of the host Visual Studio prompt."""
    monkeypatch.delenv("VCToolsInstallDir", raising=False)
    monkeypatch.delenv("VCINSTALLDIR", raising=False)


def write_stub(directory: Path, name: str, body: str) -> Path:
    """Create an executable stub tool that runs on POSIX *and* Windows.

    POSIX: ``name`` is written as a shebang script and executed through the
    kernel's binfmt_script handling.

    Windows: CreateProcess cannot execute text files — a ``.exe``-named
    script fails with ``WinError 216`` (ERROR_EXE_MACHINE_TYPE_MISMATCH).
    Instead a ``name.cmd`` batch launcher re-invokes this Python interpreter
    on an implementation script; CreateProcess routes ``.cmd`` files through
    ``cmd.exe`` automatically.

    Returns the path that toolchains and argv assertions must use as the
    executable. ``body`` may start with a shebang (stripped on Windows) or
    plain Python statements.
    """
    directory.mkdir(parents=True, exist_ok=True)
    source = body if body.startswith("#!") else "#!/usr/bin/env python3\n" + body
    if os.name != "nt":
        path = directory / name
        path.write_text(source, encoding="utf-8")
        path.chmod(0o755)
        return path
    impl = directory / f"{name}.stub.py"
    # Strip exactly the shebang line, whatever its own length is — a fixed
    # offset here silently corrupts the implementation script for any body
    # that supplies a shebang other than the default "#!/usr/bin/env python3".
    impl_body = source.split("\n", 1)[1] if source.startswith("#!") else source
    impl.write_text(impl_body, encoding="utf-8")
    launcher = directory / f"{name}.cmd"
    launcher.write_text(
        '@echo off\r\n"' + str(sys.executable) + '" "' + str(impl) + '" %*\r\n',
        encoding="utf-8",
    )
    return launcher


def _gcc_available() -> bool:
    try:
        from nukebuild.toolchains.posix import GccToolchain

        GccToolchain()
        return True
    except Exception:
        return False


GCC_AVAILABLE = _gcc_available()

requires_gcc = pytest.mark.skipif(
    not GCC_AVAILABLE, reason="g++ is not available on this platform"
)


def write_project(root: Path, config: str, files: Optional[Dict[str, str]] = None) -> Path:
    """Create a NukeBuild project under ``root``.

    ``config`` is dedented and written to ``root/build.py``; ``files``
    maps relative paths to content (parent directories are created).
    Returns the config path.
    """
    config_path = root / "build.py"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(textwrap.dedent(config), encoding="utf-8")
    for relative, content in (files or {}).items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(content), encoding="utf-8")
    return config_path


@pytest.fixture
def make_project(tmp_path: Path):
    """Factory fixture creating project directories with a config and files."""

    def _make(config: str, files: Optional[Dict[str, str]] = None, name: str = "proj") -> Path:
        root = tmp_path / name
        return write_project(root, config, files)

    return _make


@pytest.fixture
def project_root(tmp_path: Path) -> Path:
    """An empty directory usable as a project root."""
    root = tmp_path / "proj"
    root.mkdir()
    return root

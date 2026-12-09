"""Per-user persistent storage used for environment discovery caches."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict

from nukebuild.utilities.jsonio import read_json, write_json_atomic


def global_storage_root() -> Path:
    """Return a writable per-user NukeBuild data directory.

    ``NUKEBUILD_HOME`` is an explicit override useful for portable installs,
    managed environments and tests. Otherwise use each platform's user-local
    data/cache convention; nothing is written into the installed Python package.
    """
    override = os.environ.get("NUKEBUILD_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "NukeBuild"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "NukeBuild"
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "nukebuild"


class GlobalStorage:
    """Small JSON-backed store for machine-specific discovery information."""

    def __init__(self) -> None:
        self.root = global_storage_root()
        self.toolchains_file = self.root / "toolchains.json"

    def read_toolchains(self) -> Dict[str, Any]:
        try:
            value = read_json(self.toolchains_file)
        except (OSError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def write_toolchains(self, data: Dict[str, Any]) -> None:
        write_json_atomic(self.toolchains_file, data)


__all__ = ["GlobalStorage", "global_storage_root"]

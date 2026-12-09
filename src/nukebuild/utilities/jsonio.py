"""JSON I/O helpers.

Fingerprints and build state rely on *canonical* JSON (sorted keys, fixed
separators) so that identical data always hashes identically. All writes are
atomic (temp file + rename) so an interrupted build never leaves a truncated
state file behind.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def canonical_json(data: Any) -> str:
    """Serialize ``data`` deterministically (sorted keys, no whitespace)."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def write_json_atomic(path: Path, data: Any, *, indent: int = 2) -> None:
    """Write ``data`` as JSON to ``path`` atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=str(path.parent), prefix=path.name, suffix=".tmp", delete=False
    )
    try:
        with handle:
            json.dump(data, handle, indent=indent, ensure_ascii=True)
            handle.write("\n")
        os.replace(handle.name, path)
    except BaseException:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


def read_json(path: Path) -> Any:
    """Read JSON from ``path``; raises ``ValueError`` on malformed content."""
    with open(path, "r", encoding="utf-8") as stream:
        return json.load(stream)


__all__ = ["canonical_json", "read_json", "write_json_atomic"]

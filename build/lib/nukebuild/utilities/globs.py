"""Source-pattern resolution.

A source entry is either an explicit path (``src/main.cpp``) or a glob
pattern (``src/**/*.cpp``). Patterns use ``pathlib`` glob syntax and are
always resolved relative to the project configuration file's directory, never
the caller's working directory. A pattern that matches nothing is an error —
typos must not silently produce an empty build.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, List, Sequence, Union

from nukebuild.diagnostics.errors import ConfigurationError

_PathLike = Union[str, Path]

_GLOB_CHARACTERS = ("*", "?", "[")


def is_pattern(entry: _PathLike) -> bool:
    """Return True if the entry should be treated as a glob pattern."""
    return any(character in str(entry) for character in _GLOB_CHARACTERS)


def resolve_sources(patterns: Sequence[_PathLike], base: Path, *, context: str = "") -> List[Path]:
    """Resolve source entries to a sorted, de-duplicated list of absolute files.

    Raises :class:`ConfigurationError` when an explicit file does not exist or
    a pattern matches nothing (with ``context`` naming the target involved).
    """
    base = base.resolve()
    resolved: List[Path] = []
    for entry in patterns:
        if is_pattern(entry):
            matches = sorted(path for path in base.glob(str(entry)) if path.is_file())
            if not matches:
                where = f" in {context}" if context else ""
                raise ConfigurationError(
                    f"source pattern '{entry}' matched no files under {base}{where}",
                    hint="check the pattern, or list files explicitly",
                )
            resolved.extend(matches)
        else:
            path = (base / str(entry)).resolve()
            if not path.is_file():
                where = f" in {context}" if context else ""
                raise ConfigurationError(f"source file not found: '{entry}'{where}")
            resolved.append(path)
    # De-duplicate while keeping deterministic order.
    return sorted(set(resolved))


def resolve_directories(entries: Sequence[_PathLike], base: Path, *, kind: str, context: str = "") -> List[Path]:
    """Resolve directory entries relative to ``base``; every one must exist."""
    base = base.resolve()
    resolved: List[Path] = []
    for entry in entries:
        path = (base / str(entry)).resolve()
        if not path.is_dir():
            where = f" in {context}" if context else ""
            raise ConfigurationError(f"{kind} directory not found: '{entry}'{where}")
        resolved.append(path)
    return _dedupe(resolved)


def _dedupe(paths: Iterable[Path]) -> List[Path]:
    seen = set()
    result = []
    for path in paths:
        if path not in seen:
            seen.add(path)
            result.append(path)
    return result

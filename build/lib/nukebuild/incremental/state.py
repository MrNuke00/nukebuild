"""Persistent build state — the incremental build's memory.

State lives in a single JSON file inside the NukeBuild-managed build
directory. Writes are atomic, and the state is saved after *every* action,
so an interrupted build resumes correctly.

An action is up-to-date only if its fingerprint is recorded, its output file
exists, and every recorded dependency still hashes to the same content.
An object file merely existing is never sufficient (specification §4.8).

Entries for configurations that no longer occur accumulate by design:
pruning would race with concurrent profile builds for no measurable gain;
``clean`` removes the whole state file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from nukebuild.incremental.fingerprints import file_hash
from nukebuild.utilities.jsonio import write_json_atomic

STATE_VERSION = 1


@dataclass
class StateEntry:
    """One recorded action: fingerprint, output and dependency hashes."""

    key: str
    output: str
    deps: Dict[str, str] = field(default_factory=dict)

    def matches(self, output: Path) -> bool:
        """True if the output exists and every dependency is unchanged."""
        if not output.is_file():
            return False
        for path, recorded_hash in self.deps.items():
            try:
                if file_hash(Path(path)) != recorded_hash:
                    return False
            except OSError:
                return False  # a dependency vanished: not up-to-date
        return True


class BuildState:
    """Load/save and query the persisted build state."""

    def __init__(self, path: Path, entries: Optional[Dict[str, StateEntry]] = None) -> None:
        self._path = path
        self._entries: Dict[str, StateEntry] = entries or {}
        self.corrupted = False

    @classmethod
    def load(cls, path: Path) -> "BuildState":
        """Load state; missing or unreadable state yields an empty state.

        A corrupt state file must never break builds — it simply means
        everything rebuilds. ``state.corrupted`` lets callers warn.
        """
        state = cls(path)
        if not path.is_file():
            return state
        try:
            with open(path, "r", encoding="utf-8") as stream:
                data = json.load(stream)
            entries = {}
            for key, entry in data.get("entries", {}).items():
                entries[key] = StateEntry(
                    key=key,
                    output=str(entry.get("output", "")),
                    deps={str(k): str(v) for k, v in entry.get("deps", {}).items()},
                )
            state._entries = entries
        except (OSError, ValueError, AttributeError):
            state.corrupted = True
        return state

    # -- queries --------------------------------------------------------------

    def entry_for(self, key: str) -> Optional[StateEntry]:
        return self._entries.get(key)

    def is_up_to_date(self, key: str, output: Path) -> bool:
        entry = self._entries.get(key)
        if entry is None:
            return False
        return entry.matches(output)

    def __len__(self) -> int:
        return len(self._entries)

    def keys(self) -> List[str]:
        return list(self._entries)

    # -- recording -------------------------------------------------------------

    def record(self, key: str, output: Path, deps: Dict[str, str]) -> None:
        self._entries[key] = StateEntry(key=key, output=str(output), deps=dict(deps))

    def save(self) -> None:
        payload = {
            "version": STATE_VERSION,
            "entries": {
                key: {"output": entry.output, "deps": entry.deps}
                for key, entry in self._entries.items()
            },
        }
        write_json_atomic(self._path, payload)


__all__ = ["BuildState", "StateEntry"]

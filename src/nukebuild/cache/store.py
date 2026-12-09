"""Persistent, typed cache variables for NukeBuild projects.

The cache is project-local and intentionally independent of the build graph.
Values are stored as JSON under the project's managed NukeBuild directory.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple

from nukebuild.diagnostics.errors import ConfigurationError
from nukebuild.utilities.jsonio import read_json, write_json_atomic

_SCHEMA_VERSION = 1
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TYPES = {"BOOL", "FILEPATH", "PATH", "STRING", "INTERNAL", "UNINITIALIZED"}


@dataclass(frozen=True)
class CacheEntry:
    name: str
    value: Any
    type: str = "STRING"
    help: str = ""
    advanced: bool = False


class CacheStore:
    """Read and update one persistent cache file."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._entries: Dict[str, CacheEntry] = {}
        if self.path.is_file():
            self._load()

    @staticmethod
    def parse_definition(definition: str) -> Tuple[str, Optional[str], str]:
        """Parse CMake-style ``NAME[:TYPE]=VALUE`` cache definitions."""
        if "=" not in definition:
            raise ConfigurationError(
                f"invalid cache definition '{definition}'",
                hint="expected NAME[:TYPE]=VALUE, for example -D SDK_ROOT:PATH=C:/SDK",
            )
        declaration, value = definition.split("=", 1)
        if ":" in declaration:
            name, value_type = declaration.split(":", 1)
            value_type = value_type.upper()
        else:
            name, value_type = declaration, None
        CacheStore._validate_name(name)
        if value_type is not None and value_type not in _TYPES:
            raise ConfigurationError(
                f"unknown cache variable type '{value_type}'",
                hint=f"available types: {', '.join(sorted(_TYPES))}",
            )
        return name, value_type, value

    @staticmethod
    def _validate_name(name: str) -> None:
        if not _NAME.match(name):
            raise ConfigurationError(
                f"invalid cache variable name '{name}'",
                hint="names must start with a letter or underscore and contain only letters, digits and underscores",
            )

    @staticmethod
    def _infer_type(value: Any) -> str:
        if isinstance(value, bool):
            return "BOOL"
        if isinstance(value, Path):
            return "PATH"
        return "STRING"

    @staticmethod
    def _coerce(value: Any, value_type: str) -> Any:
        if value_type == "BOOL":
            if isinstance(value, bool):
                return value
            text = str(value).strip().upper()
            if text in {"1", "ON", "TRUE", "YES", "Y"}:
                return True
            if text in {"", "0", "OFF", "FALSE", "NO", "N", "IGNORE", "NOTFOUND"}:
                return False
            raise ConfigurationError(f"invalid BOOL cache value '{value}'")
        if isinstance(value, Path):
            return str(value)
        if value is None:
            return ""
        if isinstance(value, (str, int, float)):
            return str(value)
        raise ConfigurationError(
            "cache variables must contain scalar values (string, number, boolean or path)"
        )

    def _load(self) -> None:
        try:
            data = read_json(self.path)
        except (OSError, ValueError) as error:
            raise ConfigurationError(f"cannot read NukeBuild cache {self.path}: {error}") from error
        if not isinstance(data, dict) or data.get("schema") != _SCHEMA_VERSION:
            raise ConfigurationError(
                f"unsupported or invalid NukeBuild cache format: {self.path}",
                hint="back up and remove the cache file, then run NukeBuild again",
            )
        raw_entries = data.get("entries", {})
        if not isinstance(raw_entries, dict):
            raise ConfigurationError(f"invalid cache entries in {self.path}")
        for name, raw in raw_entries.items():
            if not isinstance(raw, dict):
                continue
            value_type = str(raw.get("type", "STRING")).upper()
            if not _NAME.match(name) or value_type not in _TYPES:
                continue
            self._entries[name] = CacheEntry(
                name=name,
                value=self._coerce(raw.get("value", ""), value_type),
                type=value_type,
                help=str(raw.get("help", "")),
                advanced=bool(raw.get("advanced", False)),
            )

    def _save(self) -> None:
        write_json_atomic(
            self.path,
            {
                "schema": _SCHEMA_VERSION,
                "entries": {
                    name: {
                        "value": entry.value,
                        "type": entry.type,
                        "help": entry.help,
                        "advanced": entry.advanced,
                    }
                    for name, entry in sorted(self._entries.items())
                },
            },
        )

    def define(
        self,
        name: str,
        default: Any = "",
        *,
        type: Optional[str] = None,
        help: str = "",
        advanced: bool = False,
    ) -> Any:
        """Return the stored value, creating it from ``default`` if absent."""
        self._validate_name(name)
        value_type = (type or self._infer_type(default)).upper()
        if value_type not in _TYPES:
            raise ConfigurationError(f"unknown cache variable type '{value_type}'")
        existing = self._entries.get(name)
        if existing is not None:
            # An untyped -D value adopts the type declared by the project API.
            # Once typed, the user's cache type and value remain authoritative.
            if existing.type == "UNINITIALIZED":
                updated = CacheEntry(
                    name,
                    self._coerce(existing.value, value_type),
                    value_type,
                    help or existing.help,
                    advanced or existing.advanced,
                )
            else:
                updated = CacheEntry(
                    name,
                    existing.value,
                    existing.type,
                    help or existing.help,
                    advanced or existing.advanced,
                )
            if updated != existing:
                self._entries[name] = updated
                self._save()
            return updated.value
        entry = CacheEntry(name, self._coerce(default, value_type), value_type, help, advanced)
        self._entries[name] = entry
        self._save()
        return entry.value

    def set(self, name: str, value: Any, *, type: Optional[str] = None, help: str = "") -> None:
        self._validate_name(name)
        existing = self._entries.get(name)
        value_type = (type or (existing.type if existing else self._infer_type(value))).upper()
        if value_type not in _TYPES:
            raise ConfigurationError(f"unknown cache variable type '{value_type}'")
        self._entries[name] = CacheEntry(
            name, self._coerce(value, value_type), value_type,
            help or (existing.help if existing else ""),
            existing.advanced if existing else False,
        )
        self._save()

    def apply_definitions(self, definitions: Iterable[str]) -> None:
        for definition in definitions:
            name, value_type, value = self.parse_definition(definition)
            self.set(name, value, type=value_type or "UNINITIALIZED")

    def get(self, name: str) -> CacheEntry:
        try:
            return self._entries[name]
        except KeyError:
            raise ConfigurationError(f"cache variable '{name}' is not defined") from None

    def entries(self) -> Tuple[CacheEntry, ...]:
        return tuple(self._entries[name] for name in sorted(self._entries))

    def unset(self, name: str) -> bool:
        removed = self._entries.pop(name, None) is not None
        if removed:
            self._save()
        return removed

    def clear(self) -> None:
        self._entries.clear()
        self._save()


__all__ = ["CacheEntry", "CacheStore"]

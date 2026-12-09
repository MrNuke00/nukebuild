"""Compilation database (``compile_commands.json``) generation.

Entries are generated from the *actual build plan*: each entry is the exact
command the build runs (with response files expanded), the project root as
directory, and the object path as output. Nothing is reconstructed or
approximated, so clangd and the VS Code C++ extension see precisely what
``nukebuild build`` executes (specification §9).

The ``arguments`` array form is used (preferred over the legacy ``command``
string) because it needs no shell quoting and preserves paths with spaces.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from nukebuild.planner.plan import BuildPlan

DATABASE_FILENAME = "compile_commands.json"


def compile_commands_for_plan(plan: BuildPlan) -> List[Dict[str, Any]]:
    """Build the database entries for every compile action in the plan."""
    entries: List[Dict[str, Any]] = []
    for action in plan.compile_actions:
        entries.append(
            {
                "directory": str(plan.layout.project_root),
                "file": str(action.settings.source),
                "arguments": list(action.expanded_command),
                "output": str(action.output),
            }
        )
    return entries


def write_compile_commands(path: Path, entries: List[Dict[str, Any]]) -> None:
    """Write the database as formatted JSON with a trailing newline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(entries, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


__all__ = ["DATABASE_FILENAME", "compile_commands_for_plan", "write_compile_commands"]

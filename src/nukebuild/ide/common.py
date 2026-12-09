"""Shared, safe IDE-file generation helpers.

Rule (specification §8.2): never overwrite user-owned files. Generated
entries are *merged* into existing files — previously generated NukeBuild
entries are replaced, everything the user added is preserved byte for byte.
Files that exist but cannot be parsed are never touched unless ``--force``
is passed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List

from nukebuild.diagnostics.errors import NukeBuildError

LABEL_PREFIX = "nukebuild: "


def load_json_or_refuse(path: Path) -> Any:
    """Parse an existing JSON file; refuse to touch what we can't read."""
    try:
        with open(path, "r", encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError) as error:
        raise NukeBuildError(
            f"cannot parse existing {path.name}: {error}. "
            "Fix the file manually or re-run with --force to overwrite it"
        ) from error


def write_json_file(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def merge_or_write(
    path: Path,
    create: Callable[[], Any],
    merge: Callable[[Any], Any],
    *,
    force: bool,
) -> Any:
    """Create ``path`` or merge into it; returns the data finally written."""
    if path.exists() and not force:
        existing = load_json_or_refuse(path)
        data = merge(existing)
    else:
        data = create()
    write_json_file(path, data)
    return data



def generate_compilation_database(model, toolchain, profile, path: Path) -> Path:
    """Generate an IDE-local compilation database from NukeBuild's real plan."""
    from nukebuild.executor.compile_commands import (
        compile_commands_for_plan,
        write_compile_commands,
    )
    from nukebuild.planner.plan import BuildPlanner

    plan = BuildPlanner(model, toolchain).plan(profile=profile)
    write_compile_commands(path, compile_commands_for_plan(plan))
    return path


def keep_user_tasks(tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Drop previously generated tasks, keep everything else, in order."""
    kept = []
    for task in tasks:
        if isinstance(task, dict):
            label = task.get("label")
            if isinstance(label, str) and label.startswith(LABEL_PREFIX):
                continue
        kept.append(task)
    return kept


def keep_user_configurations(configurations: List[Dict[str, Any]], generated_name: str) -> List[Dict[str, Any]]:
    """Drop the generated configuration, keep user configurations."""
    kept = []
    for configuration in configurations:
        if isinstance(configuration, dict) and configuration.get("name") == generated_name:
            continue
        kept.append(configuration)
    return kept


__all__ = [
    "LABEL_PREFIX",
    "generate_compilation_database",
    "keep_user_configurations",
    "keep_user_tasks",
    "load_json_or_refuse",
    "merge_or_write",
    "write_json_file",
]

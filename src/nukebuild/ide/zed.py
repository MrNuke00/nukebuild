"""Zed integration: native tasks and project-local clangd configuration.

Generated into ``.zed/``: tasks, settings, and the compilation database. The
settings direct clangd to the database in that directory, keeping Zed-specific
files separate from the project's build configuration. All build tasks still
invoke the same NukeBuild CLI used from the terminal.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from nukebuild.ide.base import DevelopmentEnvironment, EnvironmentTask, IntegrationRequest, IntegrationResult
from nukebuild.ide.common import (
    generate_compilation_database,
    keep_user_tasks,
    merge_or_write,
    write_json_file,
    load_json_or_refuse,
)
from nukebuild.model.project import ProjectModel

ZED_TASKS_PATH = Path(".zed") / "tasks.json"
ZED_SETTINGS_PATH = Path(".zed") / "settings.json"
ZED_COMPDB_PATH = Path(".zed") / "compile_commands.json"


class ZedEnvironment(DevelopmentEnvironment):
    """Zed, through task files that invoke the nukebuild CLI."""

    @property
    def identifier(self) -> str:
        return "zed"

    @property
    def description(self) -> str:
        return "Zed"

    def detect(self) -> bool:
        """Detect a Zed executable from PATH or common installation roots."""
        if shutil.which("zed"):
            return True
        roots = [Path(os.environ.get("LOCALAPPDATA", "")), Path(os.environ.get("PROGRAMFILES", ""))]
        return any((root / relative).is_file() for root in roots if str(root) != "." for relative in (
            Path("Programs/Zed/Zed.exe"), Path("Zed/Zed.exe")
        ))

    def compilation_database_path(self, root: Path) -> Optional[Path]:
        path = root / ZED_COMPDB_PATH
        return path if path.is_file() else None

    def project_files(self, root: Path) -> tuple[Path, ...]:
        """Detect an existing Zed workspace configuration."""
        folder = root / ".zed"
        return tuple(sorted(path for path in folder.rglob("*") if path.is_file())) if folder.is_dir() else ()

    def task_definitions(self, request: IntegrationRequest) -> tuple[EnvironmentTask, ...]:
        return (
            EnvironmentTask("build", arguments=("build",), group="build", is_default=True),
            EnvironmentTask("rebuild", arguments=("rebuild",)),
            EnvironmentTask("clean", arguments=("clean",)),
            EnvironmentTask("run", arguments=("run",)),
        )

    def configure_build_integration(self, request: IntegrationRequest) -> IntegrationResult:
        """Generate (or merge into) ``.zed/tasks.json``."""
        path = generate_zed_tasks(request.model, force=request.force, tasks=self.task_definitions(request))
        return IntegrationResult(paths=[path])

    def configure_intellisense(self, request: IntegrationRequest) -> IntegrationResult:
        """Generate the local clangd database and point Zed to its directory."""
        database = generate_compilation_database(
            request.model, request.toolchain(), request.profile,
            request.model.root / ZED_COMPDB_PATH,
        )
        settings = generate_zed_settings(request.model.root, force=request.force)
        return IntegrationResult(paths=[database, settings])


def zed_tasks(tasks=None) -> List[Dict[str, Any]]:
    """Translate neutral task definitions into Zed's native task schema."""
    from nukebuild.ide.base import EnvironmentTask

    definitions = tasks or (
        EnvironmentTask("build", arguments=("build",), group="build", is_default=True),
        EnvironmentTask("rebuild", arguments=("rebuild",)),
        EnvironmentTask("clean", arguments=("clean",)),
        EnvironmentTask("run", arguments=("run",)),
    )
    return [
        {
            "label": task.label,
            "command": task.command,
            "args": list(task.arguments),
            "cwd": "$ZED_WORKTREE_ROOT",
            "reveal": "always",
        }
        for task in definitions
    ]


def generate_zed_tasks(model: ProjectModel, *, force: bool = False, tasks=None) -> Path:
    """Generate (or merge into) ``.zed/tasks.json``; returns the file path."""
    path = model.root / ZED_TASKS_PATH
    merge_or_write(
        path,
        create=lambda: zed_tasks(tasks),
        merge=lambda existing: _merge(existing, tasks),
        force=force,
    )
    return path


def _merge(existing: Any, task_definitions=None) -> List[Dict[str, Any]]:
    if not isinstance(existing, list):
        return zed_tasks(task_definitions)
    merged_tasks = keep_user_tasks([task for task in existing if isinstance(task, dict)])
    merged_tasks.extend(zed_tasks(task_definitions))
    return merged_tasks


def generate_zed_settings(root: Path, *, force: bool = False) -> Path:
    """Merge the project-local clangd database location into Zed settings."""
    path = root / ZED_SETTINGS_PATH
    if path.exists() and not force:
        data = load_json_or_refuse(path)
        if not isinstance(data, dict):
            raise ValueError(f"expected a JSON object in {path}")
        merged = dict(data)
    else:
        merged = {}

    lsp = merged.get("lsp", {})
    if not isinstance(lsp, dict):
        raise ValueError(f"expected 'lsp' to be an object in {path}")
    lsp = dict(lsp)
    clangd = lsp.get("clangd", {})
    if not isinstance(clangd, dict):
        raise ValueError(f"expected 'lsp.clangd' to be an object in {path}")
    clangd = dict(clangd)
    binary = clangd.get("binary", {})
    if not isinstance(binary, dict):
        raise ValueError(f"expected 'lsp.clangd.binary' to be an object in {path}")
    binary = dict(binary)
    arguments = binary.get("arguments", [])
    if not isinstance(arguments, list) or not all(isinstance(item, str) for item in arguments):
        raise ValueError(f"expected 'lsp.clangd.binary.arguments' to be a string array in {path}")
    arguments = [item for item in arguments if not item.startswith("--compile-commands-dir") ]
    arguments.append("--compile-commands-dir=.zed")
    binary["arguments"] = arguments
    clangd["binary"] = binary
    lsp["clangd"] = clangd
    merged["lsp"] = lsp
    write_json_file(path, merged)
    return path


__all__ = ["ZedEnvironment", "generate_zed_settings", "generate_zed_tasks", "zed_tasks"]

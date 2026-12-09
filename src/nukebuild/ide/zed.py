"""Zed integration: task files that invoke the NukeBuild CLI.

Generated into ``.zed/tasks.json`` using Zed's task format. Every task runs
the same ``nukebuild`` CLI the terminal uses — Zed never builds through a
second engine (specification §8.1). Language intelligence comes from the
generated ``compile_commands.json`` (``nukebuild compdb``), which Zed's
clangd-based C++ support picks up from the project root automatically —
Zed needs no IntelliSense configuration of its own, so the environment
deliberately implements only build integration.

Generation needs no toolchain: Zed tasks only invoke the CLI, so this works
even on machines with no compiler installed yet.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Dict, List

from nukebuild.ide.base import DevelopmentEnvironment, EnvironmentTask, IntegrationRequest, IntegrationResult
from nukebuild.ide.common import keep_user_tasks, merge_or_write
from nukebuild.model.project import ProjectModel

ZED_TASKS_PATH = Path(".zed") / "tasks.json"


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
        """Generate (or merge into) ``.zed/tasks.json``.

        The tasks only invoke the CLI, so this operation never resolves a
        toolchain — no compiler has to be installed.
        """
        path = generate_zed_tasks(request.model, force=request.force, tasks=self.task_definitions(request))
        return IntegrationResult(
            paths=[path],
            notes=["run 'nukebuild compdb' for clangd language intelligence"],
        )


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


__all__ = ["ZedEnvironment", "generate_zed_tasks", "zed_tasks"]

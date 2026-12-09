"""Visual Studio Code integration: tasks, problem matchers, IntelliSense.

Generated into ``.vscode/``: tasks, IntelliSense properties, and a local
compilation database.
All tasks invoke the same ``nukebuild`` CLI the terminal uses; compiler
diagnostics surface through a problem matcher that matches the *active*
toolchain's output format (GCC/Clang vs. MSVC); IntelliSense is pointed at
the generated ``compile_commands.json`` plus the project's include paths and
defines, the resolved compiler path, language standard and (for MSVC) the
Windows SDK version. Existing user tasks and configurations are merged,
never overwritten (specification §8.2).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Optional

from nukebuild.ide.base import DevelopmentEnvironment, EnvironmentTask, IntegrationRequest, IntegrationResult
from nukebuild.ide.common import (
    generate_compilation_database,
    keep_user_configurations,
    keep_user_tasks,
    merge_or_write,
)
from nukebuild.model.project import ProjectModel
from nukebuild.model.toolchain import ToolchainId
from nukebuild.toolchains.base import Toolchain

TASKS_PATH = Path(".vscode") / "tasks.json"
CPP_PROPERTIES_PATH = Path(".vscode") / "c_cpp_properties.json"
COMPDB_PATH = Path(".vscode") / "compile_commands.json"
INTELLISENSE_CONFIGURATION = "NukeBuild"


class VSCodeEnvironment(DevelopmentEnvironment):
    """VS Code, through CLI tasks and an IntelliSense configuration."""

    @property
    def identifier(self) -> str:
        return "vscode"

    @property
    def description(self) -> str:
        return "VS Code"

    def detect(self) -> bool:
        """Detect a VS Code executable from PATH or standard install roots."""
        if shutil.which("code") or shutil.which("code.cmd"):
            return True
        roots = [Path(os.environ.get("LOCALAPPDATA", "")), Path(os.environ.get("PROGRAMFILES", ""))]
        return any((root / relative).is_file() for root in roots if str(root) != "." for relative in (
            Path("Programs/Microsoft VS Code/Code.exe"), Path("Microsoft VS Code/Code.exe")
        ))

    def compilation_database_path(self, root: Path) -> Optional[Path]:
        path = root / COMPDB_PATH
        return path if path.is_file() else None

    def project_files(self, root: Path) -> tuple[Path, ...]:
        """Detect an existing VS Code workspace configuration."""
        folder = root / ".vscode"
        files = tuple(sorted(path for path in folder.rglob("*") if path.is_file())) if folder.is_dir() else ()
        workspaces = tuple(sorted(path for path in root.glob("*.code-workspace") if path.is_file()))
        return files + workspaces

    def task_definitions(self, request: IntegrationRequest) -> tuple[EnvironmentTask, ...]:
        # VS Code problem matching is compiler-specific, so task discovery
        # resolves the same cached toolchain used by IntelliSense generation.
        return (
            EnvironmentTask("build", arguments=("build",), group="build", is_default=True),
            EnvironmentTask("rebuild", arguments=("rebuild",)),
            EnvironmentTask("clean", arguments=("clean",)),
            EnvironmentTask("run", arguments=("run",)),
        )

    def configure_build_integration(self, request: IntegrationRequest) -> IntegrationResult:
        """Generate (or merge into) ``.vscode/tasks.json``.

        The tasks invoke the CLI, but their problem matcher must match the
        *active* toolchain's diagnostics format — so this operation needs
        compiler information even though the tasks themselves are pure CLI
        invocations (requirements are per operation, not per environment).
        """
        toolchain = request.toolchain()
        path = generate_vscode_tasks(request.model, toolchain, force=request.force, tasks=self.task_definitions(request))
        return IntegrationResult(paths=[path])

    def configure_intellisense(self, request: IntegrationRequest) -> IntegrationResult:
        """Generate (or merge into) ``.vscode/c_cpp_properties.json``.

        The configuration is built from compiler information — the resolved
        compiler path, IntelliSense mode and (for MSVC) the Windows SDK
        version — plus the project's include paths, definitions and C++
        standard, and a pointer to the generated compilation database.
        """
        toolchain = request.toolchain()
        path = generate_c_cpp_properties(request.model, toolchain, force=request.force)
        database = generate_compilation_database(
            request.model, toolchain, request.profile, request.model.root / COMPDB_PATH
        )
        return IntegrationResult(paths=[path, database])

# MSVC diagnostics look like: file(line): error C2143: message
_MSVC_MATCHER = {
    "owner": "cpp",
    "fileLocation": ["relative", "${workspaceFolder}"],
    "pattern": {
        "regexp": "^(.*)\\((\\d+)\\):\\s+(error|fatal error|warning)\\s+(C\\d+):\\s+(.*)$",
        "file": 1,
        "line": 2,
        "severity": 3,
        "code": 4,
        "message": 5,
    },
}


def problem_matcher(toolchain: Toolchain) -> Any:
    """The VS Code problem matcher matching the toolchain's diagnostics."""
    if toolchain.identifier in (ToolchainId.MSVC, ToolchainId.CLANG_CL):
        return _MSVC_MATCHER
    return "$gcc"


def vscode_tasks(toolchain: Toolchain, tasks=None) -> List[Dict[str, Any]]:
    """Translate neutral task definitions into VS Code's native schema."""
    from nukebuild.ide.base import EnvironmentTask

    matcher = problem_matcher(toolchain)
    definitions = tasks or (
        EnvironmentTask("build", arguments=("build",), group="build", is_default=True),
        EnvironmentTask("rebuild", arguments=("rebuild",)),
        EnvironmentTask("clean", arguments=("clean",)),
        EnvironmentTask("run", arguments=("run",)),
    )
    output = []
    for definition in definitions:
        entry: Dict[str, Any] = {
            "label": definition.label,
            "type": "process",
            "command": definition.command,
            "args": list(definition.arguments),
            "problemMatcher": matcher,
        }
        if definition.group:
            entry["group"] = {"kind": definition.group, "isDefault": definition.is_default}
        output.append(entry)
    return output


def generate_vscode_tasks(
    model: ProjectModel, toolchain: Toolchain, *, force: bool = False, tasks=None
) -> Path:
    """Generate (or merge into) ``.vscode/tasks.json``."""
    path = model.root / TASKS_PATH

    def create() -> Dict[str, Any]:
        return {"version": "2.0.0", "tasks": vscode_tasks(toolchain, tasks)}

    def merge(existing: Any) -> Dict[str, Any]:
        if not isinstance(existing, dict) or "tasks" not in existing:
            return create()
        merged = dict(existing)
        merged_tasks = keep_user_tasks(list(existing.get("tasks", [])))
        merged_tasks.extend(vscode_tasks(toolchain, tasks))
        merged["tasks"] = merged_tasks
        merged.setdefault("version", "2.0.0")
        return merged

    merge_or_write(path, create=create, merge=merge, force=force)
    return path


def intellisense_mode(toolchain: Toolchain) -> str:
    if toolchain.identifier in (ToolchainId.MSVC, ToolchainId.CLANG_CL):
        return "msvc-x64"
    return "gcc-x64"


def generate_c_cpp_properties(
    model: ProjectModel, toolchain: Toolchain, *, force: bool = False
) -> Path:
    """Generate (or merge into) ``.vscode/c_cpp_properties.json``.

    The configuration carries the union of every target's include paths and
    definitions, the resolved compiler path, the C++ standard, the
    IntelliSense mode, (for MSVC) the Windows SDK version, and a pointer to
    the generated compilation database.
    """
    path = model.root / CPP_PROPERTIES_PATH
    include_paths = sorted(
        {f"${{workspaceFolder}}/{_relative(directory, model.root)}" for directory in _include_dirs(model)}
    )
    defines = sorted({define for define in _defines(model)})
    compiler_path = str(toolchain.compiler_executable) if toolchain.compiler_executable else None

    def create() -> Dict[str, Any]:
        return {"configurations": [_configuration(model, toolchain, include_paths, defines, compiler_path)]}

    def merge(existing: Any) -> Dict[str, Any]:
        if not isinstance(existing, dict):
            return create()
        merged = dict(existing)
        configurations = keep_user_configurations(
            list(existing.get("configurations", [])), INTELLISENSE_CONFIGURATION
        )
        configurations.append(_configuration(model, toolchain, include_paths, defines, compiler_path))
        merged["configurations"] = configurations
        return merged

    merge_or_write(path, create=create, merge=merge, force=force)
    return path


def _configuration(
    model: ProjectModel,
    toolchain: Toolchain,
    include_paths: List[str],
    defines: List[str],
    compiler_path: Optional[str],
) -> Dict[str, Any]:
    configuration: Dict[str, Any] = {
        "name": INTELLISENSE_CONFIGURATION,
        "compileCommands": "${workspaceFolder}/.vscode/compile_commands.json",
        "includePath": include_paths,
        "defines": defines,
        "intelliSenseMode": intellisense_mode(toolchain),
    }
    if compiler_path:
        configuration["compilerPath"] = compiler_path
    cpp_standard = _cpp_standard(model)
    if cpp_standard:
        configuration["cppStandard"] = f"c++{cpp_standard}"
    windows_sdk_version = getattr(toolchain, "windows_sdk_version", None)
    if windows_sdk_version:
        configuration["windowsSdkVersion"] = windows_sdk_version
    return configuration


def _cpp_standard(model: ProjectModel) -> Optional[str]:
    """The project's dominant C++ standard (explicit target setting wins)."""
    for target in model.targets.values():
        if target.cpp_standard is not None:
            return target.cpp_standard
    return None


def _include_dirs(model: ProjectModel) -> List[Path]:
    directories: List[Path] = []
    for target in model.targets.values():
        directories.extend(target.include_dirs)
    return directories


def _defines(model: ProjectModel) -> List[str]:
    defines: List[str] = []
    for target in model.targets.values():
        defines.extend(target.defines)
    return defines


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


__all__ = [
    "VSCodeEnvironment",
    "generate_c_cpp_properties",
    "generate_vscode_tasks",
    "intellisense_mode",
    "problem_matcher",
    "vscode_tasks",
]

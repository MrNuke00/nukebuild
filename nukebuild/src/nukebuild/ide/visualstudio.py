"""Visual Studio 2022–2026 integration through the native Open Folder model.

Visual Studio's Open Folder workflow is the appropriate project model for
NukeBuild: it displays the real directory tree without requiring a generated
.sln/.vcxproj pair. NukeBuild supplies the C++ browsing configuration,
build tasks, and launch configurations through Visual Studio's documented
JSON files:

* ``CppProperties.json`` at the workspace root (required by Visual Studio)
* ``.vs/tasks.vs.json`` for build/rebuild/clean/run commands
* ``.vs/launch.vs.json`` for executable startup/debug targets

Visual Studio requires these locations for its native Open Folder model. The
`.vs` directory groups the task and launch files; `CppProperties.json` must
remain at the workspace root for C++ browsing and IntelliSense.

The files are merged conservatively. Existing user configurations and tasks
are retained; only entries owned by NukeBuild are replaced. ``--force``
explicitly replaces the generated JSON files.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from nukebuild.diagnostics.errors import NukeBuildError
from nukebuild.ide.base import DevelopmentEnvironment, IntegrationRequest, IntegrationResult
from nukebuild.ide.common import load_json_or_refuse, write_json_file
from nukebuild.model.layout import OutputLayout
from nukebuild.model.project import ProjectModel
from nukebuild.model.toolchain import ToolchainId
from nukebuild.toolchains.base import Toolchain

CPP_PROPERTIES_FILENAME = "CppProperties.json"
TASKS_PATH = Path(".vs") / "tasks.vs.json"
LAUNCH_PATH = Path(".vs") / "launch.vs.json"
_GENERATED_CONFIGURATION = "NukeBuild"
_TASK_PREFIX = "NukeBuild: "
_LAUNCH_PREFIX = "NukeBuild: "


class VisualStudioEnvironment(DevelopmentEnvironment):
    """Visual Studio integration using its native Open Folder workflow."""

    @property
    def identifier(self) -> str:
        return "visualstudio"

    @property
    def description(self) -> str:
        return "Visual Studio"

    def detect(self) -> bool:
        """Detect a Visual Studio installation without requiring a dev prompt."""
        import os
        import shutil
        import subprocess

        if os.environ.get("VSINSTALLDIR") or shutil.which("devenv"):
            return True
        program_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        vswhere = Path(program_files_x86) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
        if not vswhere.is_file():
            return False
        try:
            result = subprocess.run(
                [str(vswhere), "-latest", "-property", "installationPath"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0 and bool(result.stdout.strip())

    def project_files(self, root: Path) -> tuple[Path, ...]:
        """Detect Visual Studio Open Folder settings or legacy solution files."""
        patterns = ("*.sln", "*.slnx", "*.vcxproj", CPP_PROPERTIES_FILENAME)
        files = {path for pattern in patterns for path in root.glob(pattern) if path.is_file()}
        vs_dir = root / ".vs"
        if vs_dir.is_dir():
            files.update(
                path for path in (vs_dir / "tasks.vs.json", vs_dir / "launch.vs.json")
                if path.is_file()
            )
        return tuple(sorted(files))

    def configure_project_integration(self, request: IntegrationRequest) -> IntegrationResult:
        """Generate Visual Studio Open Folder configuration files."""
        toolchain = request.toolchain()
        paths = generate_visual_studio(request.model, toolchain, force=request.force)
        notes = [
            "open the project directory with File > Open > Folder; no .sln or .vcxproj is required",
            "Visual Studio displays the real files and folders from disk",
        ]
        if not request.model.executables():
            notes.append("no executable targets were defined; launch.vs.json was not generated")
        return IntegrationResult(paths=paths, notes=notes)


def generate_visual_studio(
    model: ProjectModel, toolchain: Toolchain, *, force: bool = False
) -> List[Path]:
    """Generate Open Folder configuration; return the files written.

    The workspace's source tree is deliberately not copied into a project
    file: Visual Studio Open Folder browses the actual directory structure.
    """
    cpp_path = model.root / CPP_PROPERTIES_FILENAME
    tasks_path = model.root / TASKS_PATH
    launch_path = model.root / LAUNCH_PATH

    cpp_data = _cpp_properties(model, toolchain)
    tasks_data = _tasks_json(model, toolchain)
    launch_data = _launch_json(model, toolchain)

    _write_merged(cpp_path, cpp_data, "configurations", _is_generated_cpp_configuration, force)
    _write_merged(tasks_path, tasks_data, "tasks", _is_generated_task, force)

    paths = [cpp_path, tasks_path]
    if launch_data["configurations"] or launch_path.exists():
        _write_merged(launch_path, launch_data, "configurations", _is_generated_launch, force)
        paths.append(launch_path)
    return paths


def _write_merged(
    path: Path,
    generated: Dict[str, Any],
    collection_key: str,
    is_generated,
    force: bool,
) -> None:
    if force or not path.exists():
        write_json_file(path, generated)
        return

    existing = load_json_or_refuse(path)
    if not isinstance(existing, dict):
        raise NukeBuildError(
            f"cannot merge generated settings into {path.name}: expected a JSON object; "
            "fix the file manually or re-run with --force to replace it"
        )

    current_items = existing.get(collection_key, [])
    if not isinstance(current_items, list):
        raise NukeBuildError(
            f"cannot merge generated settings into {path.name}: '{collection_key}' must be a JSON array; "
            "fix the file manually or re-run with --force to replace it"
        )

    merged = dict(existing)
    preserved = [item for item in current_items if not is_generated(item)]
    merged[collection_key] = preserved + list(generated[collection_key])
    merged.setdefault("version", generated.get("version", "0.2.1"))
    write_json_file(path, merged)


def _is_generated_cpp_configuration(item: Any) -> bool:
    return isinstance(item, dict) and str(item.get("name", "")).startswith(_GENERATED_CONFIGURATION + " | ")


def _is_generated_task(item: Any) -> bool:
    return isinstance(item, dict) and str(item.get("taskLabel", "")).startswith(_TASK_PREFIX)


def _is_generated_launch(item: Any) -> bool:
    return isinstance(item, dict) and str(item.get("name", "")).startswith(_LAUNCH_PREFIX)


def _cpp_properties(model: ProjectModel, toolchain: Toolchain) -> Dict[str, Any]:
    include_paths = ["${workspaceRoot}/**"]
    include_paths.extend(_path_for_visual_studio(path, model.root) for path in _include_dirs(model))
    include_paths.extend(_path_for_visual_studio(path, model.root) for path in toolchain.system_include_dirs())
    include_paths = list(dict.fromkeys(include_paths))

    configurations = []
    for profile_name in _ordered_profiles(model):
        configuration: Dict[str, Any] = {
            "name": f"{_GENERATED_CONFIGURATION} | {profile_name.capitalize()}",
            "includePath": include_paths,
            "defines": _defines(model, profile_name),
            "intelliSenseMode": _intellisense_mode(toolchain),
        }
        environments = _inherited_environments(toolchain)
        if environments:
            configuration["inheritEnvironments"] = environments

        compiler_switches = _compiler_switches(model, toolchain, profile_name)
        if compiler_switches:
            configuration["compilerSwitches"] = compiler_switches
        configurations.append(configuration)

    return {"configurations": configurations}


def _intellisense_mode(toolchain: Toolchain) -> str:
    if toolchain.identifier is ToolchainId.MSVC:
        return "windows-msvc-x64"
    if toolchain.identifier is ToolchainId.CLANG_CL:
        return "windows-clang-x64"
    # Visual Studio's documented MSYS2/MinGW Open Folder configuration uses
    # the GCC IntelliSense engine even when the host itself is Windows.
    return "linux-gcc-x64"


def _inherited_environments(toolchain: Toolchain) -> List[str]:
    if toolchain.identifier in (ToolchainId.MSVC, ToolchainId.CLANG_CL):
        return ["msvc_x64"]
    return []


def _compiler_switches(model: ProjectModel, toolchain: Toolchain, profile_name: str) -> List[str]:
    switches: List[str] = []
    standard = _cpp_standard(model)
    if standard:
        if toolchain.identifier in (ToolchainId.MSVC, ToolchainId.CLANG_CL):
            switches.append(f"/std:c++{standard}")
        else:
            switches.append(f"-std=c++{standard}")

    profile = model.profiles[profile_name]
    for option in profile.compile_options:
        if option not in switches:
            switches.append(option)
    for target in model.targets.values():
        for option in target.compile_options + target.profile_override(profile_name).compile_options:
            if option not in switches:
                switches.append(option)
    return switches


def _tasks_json(model: ProjectModel, toolchain: Toolchain) -> Dict[str, Any]:
    tasks: List[Dict[str, Any]] = []
    profiles = _ordered_profiles(model)
    for profile in profiles:
        profile_label = profile.capitalize()
        tasks.append(_task(
            f"Build | {profile_label}", ["build", "--profile", profile], "build"
        ))
        tasks.append(_task(
            f"Rebuild | {profile_label}", ["rebuild", "--profile", profile], "rebuild"
        ))
    tasks.append(_task("Clean", ["clean"], "clean"))

    layout = OutputLayout(model.root, model.build_dir)
    for target_name in model.executables():
        target = model.targets[target_name]
        for profile in profiles:
            output = layout.target_output(
                toolchain.identifier.directory_name,
                profile,
                target,
                executable_suffix=toolchain.executable_suffix,
                static_suffix=toolchain.static_library_suffix,
                shared_suffix=toolchain.shared_library_suffix,
            )
            tasks.append(_task(
                f"Run | {target_name} | {profile.capitalize()}",
                ["run", "--profile", profile, target_name],
                "custom",
                applies_to=_relative_to_root(output, model.root),
            ))
    return {"version": "0.2.1", "tasks": tasks}


def _task(
    name: str,
    arguments: Sequence[str],
    context_type: str,
    *,
    applies_to: str = "/",
) -> Dict[str, Any]:
    return {
        "taskLabel": _TASK_PREFIX + name,
        "appliesTo": applies_to,
        "type": "launch",
        "contextType": context_type,
        "command": "nukebuild",
        "args": list(arguments),
        "workingDirectory": "${workspaceRoot}",
    }


def _launch_json(model: ProjectModel, toolchain: Toolchain) -> Dict[str, Any]:
    layout = OutputLayout(model.root, model.build_dir)
    configurations: List[Dict[str, Any]] = []
    default_target = model.default_run_target()
    target_names = list(model.executables())
    if default_target in target_names:
        target_names.remove(default_target)
        target_names.insert(0, default_target)

    for target_name in target_names:
        target = model.targets[target_name]
        for profile in _ordered_profiles(model):
            output = layout.target_output(
                toolchain.identifier.directory_name,
                profile,
                target,
                executable_suffix=toolchain.executable_suffix,
                static_suffix=toolchain.static_library_suffix,
                shared_suffix=toolchain.shared_library_suffix,
            )
            relative_output = _relative_to_root(output, model.root)
            configurations.append({
                "type": "default",
                "project": relative_output,
                "name": f"{_LAUNCH_PREFIX}Run | {target_name} | {profile.capitalize()}",
                "currentDir": "${workspaceRoot}",
                "args": [],
            })
    return {"version": "0.2.1", "defaults": {}, "configurations": configurations}


def _ordered_profiles(model: ProjectModel) -> List[str]:
    names = list(model.profiles)
    if model.default_profile in names:
        names.remove(model.default_profile)
        names.insert(0, model.default_profile)
    return names


def _include_dirs(model: ProjectModel) -> List[Path]:
    directories: List[Path] = []
    for target in model.targets.values():
        directories.extend(target.include_dirs)
    return list(dict.fromkeys(directories))


def _defines(model: ProjectModel, profile_name: str) -> List[str]:
    defines: List[str] = []
    for target in model.targets.values():
        candidates = (
            *target.defines,
            *model.profiles[profile_name].defines,
            *target.profile_override(profile_name).defines,
        )
        for define in candidates:
            if define not in defines:
                defines.append(define)
    if not model.targets:
        for define in model.profiles[profile_name].defines:
            if define not in defines:
                defines.append(define)
    return defines


def _cpp_standard(model: ProjectModel) -> Optional[str]:
    for target in model.targets.values():
        if target.cpp_standard is not None:
            return target.cpp_standard
    return None


def _path_for_visual_studio(path: Path, root: Path) -> str:
    try:
        relative = path.resolve().relative_to(root.resolve())
    except ValueError:
        relative = path
    return str(relative).replace("\\", "/")


def _relative_to_root(path: Path, root: Path) -> str:
    try:
        relative = path.resolve().relative_to(root.resolve())
    except ValueError:
        relative = path
    return str(relative).replace("\\", "/")


__all__ = [
    "CPP_PROPERTIES_FILENAME",
    "LAUNCH_PATH",
    "TASKS_PATH",
    "VisualStudioEnvironment",
    "generate_visual_studio",
]

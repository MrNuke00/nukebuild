"""Build planner — the validated model turned into an explicit, ordered plan.

The planner walks the build graph in dependency order and emits one
:class:`BuildAction` per compilation, archive and link step. Each action
carries its resolved settings, the exact command (produced by the toolchain
from those settings) and its output path — so plan inspection, incremental
state and the compilation database all describe the *actual* build, never a
reconstruction of it.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple, Union

from nukebuild.diagnostics.errors import ConfigurationError
from nukebuild.graph.build_graph import BuildGraph
from nukebuild.model.layout import OutputLayout
from nukebuild.model.profile import ProfileModel
from nukebuild.model.project import ProjectModel
from nukebuild.model.target import TargetKind, TargetModel
from nukebuild.planner.settings import ArchiveSettings, CompileSettings, LinkSettings
from nukebuild.toolchains.base import CompileCommand, DependencyCapture, ResponseFile, Toolchain


class ActionKind(enum.Enum):
    """What a build action does."""

    COMPILE = "compile"
    ARCHIVE = "archive"
    LINK = "link"


@dataclass(frozen=True)
class BuildAction:
    """One executable build step with everything needed to run and track it."""

    kind: ActionKind
    target: str
    description: str
    output: Path
    inputs: Tuple[Path, ...]
    settings: Union[CompileSettings, ArchiveSettings, LinkSettings]
    command: Tuple[str, ...]
    expanded_command: Tuple[str, ...]
    response_files: Tuple[ResponseFile, ...] = ()
    dependency_capture: Optional[DependencyCapture] = None


@dataclass(frozen=True)
class BuildPlan:
    """An ordered, explicit plan of build actions for one profile + toolchain."""

    model: ProjectModel
    project_name: str
    profile: ProfileModel
    toolchain: Toolchain
    layout: OutputLayout
    actions: Tuple[BuildAction, ...]

    @property
    def compile_actions(self) -> Tuple[BuildAction, ...]:
        return tuple(action for action in self.actions if action.kind is ActionKind.COMPILE)

    @property
    def link_actions(self) -> Tuple[BuildAction, ...]:
        return tuple(action for action in self.actions if action.kind is ActionKind.LINK)

    @property
    def archive_actions(self) -> Tuple[BuildAction, ...]:
        return tuple(action for action in self.actions if action.kind is ActionKind.ARCHIVE)

    def actions_for_target(self, target: str) -> Tuple[BuildAction, ...]:
        return tuple(action for action in self.actions if action.target == target)

    def describe(self) -> str:
        """Human-readable plan inspection for ``--dry-run`` style output."""
        root = self.layout.project_root
        lines = [
            f"plan: {self.project_name} — profile '{self.profile.name}', "
            f"toolchain {self.toolchain.description}"
        ]
        for action in self.actions:
            output = _display(action.output, root)
            lines.append(f"  [{action.kind.value}] {action.description} -> {output}")
        counts = (
            f"{len(self.compile_actions)} compile, "
            f"{len(self.archive_actions)} archive, "
            f"{len(self.link_actions)} link"
        )
        lines.append(f"  ({counts})")
        return "\n".join(lines)


def _display(path: Path, root: Path) -> str:
    """Render a path for human-readable output with forward slashes on every
    platform, matching the convention of other build tools (Ninja, CMake)."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


class BuildPlanner:
    """Turns a validated project model into an explicit :class:`BuildPlan`."""

    def __init__(self, model: ProjectModel, toolchain: Toolchain) -> None:
        self._model = model
        self._toolchain = toolchain
        self._layout = OutputLayout(model.root, model.build_dir)
        self._graph = BuildGraph(model)

    def plan(
        self,
        *,
        profile: Optional[str] = None,
        targets: Optional[Sequence[str]] = None,
    ) -> BuildPlan:
        """Plan a build.

        ``profile`` selects the build profile (default: the project's
        default); ``targets`` restricts the build to those targets and
        their transitive dependencies (default: every target).
        """
        resolved_profile = self._resolve_profile(profile)
        order = self._graph.order_for(targets)
        actions: List[BuildAction] = []
        for name in order:
            actions.extend(
                self._actions_for_target(self._model.targets[name], resolved_profile)
            )
        return BuildPlan(
            model=self._model,
            project_name=self._model.name,
            profile=resolved_profile,
            toolchain=self._toolchain,
            layout=self._layout,
            actions=tuple(actions),
        )

    # -- internals -----------------------------------------------------------

    def _resolve_profile(self, profile_name: Optional[str]) -> ProfileModel:
        name = profile_name if profile_name is not None else self._model.default_profile
        if name not in self._model.profiles:
            available = ", ".join(self._model.profiles) or "none"
            raise ConfigurationError(
                f"unknown profile '{name}' (available: {available})",
                hint="use project.profile(...) to define it",
            )
        return self._model.profiles[name]

    def _actions_for_target(
        self, target: TargetModel, profile: ProfileModel
    ) -> List[BuildAction]:
        identifier = self._toolchain.identifier.directory_name
        profile_name = profile.name
        output = self._layout.target_output(
            identifier,
            profile_name,
            target,
            executable_suffix=self._toolchain.executable_suffix,
            static_suffix=self._toolchain.static_library_suffix,
            shared_suffix=self._toolchain.shared_library_suffix,
        )

        objects: List[Path] = []
        actions: List[BuildAction] = []
        for source in target.sources:
            object_path = self._layout.object_file(
                identifier, profile_name, target.name, source, self._toolchain.object_suffix
            )
            settings = CompileSettings(
                target=target.name,
                profile=profile_name,
                source=source,
                include_dirs=self._effective_include_dirs(target),
                defines=target.effective_defines(profile),
                compile_options=target.effective_compile_options(profile),
                cpp_standard=target.cpp_standard,
                optimization=profile.optimization,
                debug_info=profile.debug_info,
                debug_runtime=profile.debug_runtime,
            )
            command: CompileCommand = self._toolchain.compile_command(settings, object_path)
            capture = self._toolchain.dependency_capture(settings, object_path)
            objects.append(object_path)
            actions.append(
                BuildAction(
                    kind=ActionKind.COMPILE,
                    target=target.name,
                    description=f"C++ {_display(source, self._layout.project_root)}",
                    output=object_path,
                    inputs=(source,),
                    settings=settings,
                    command=command.argv,
                    expanded_command=command.expanded_argv,
                    response_files=command.response_files,
                    dependency_capture=capture,
                )
            )

        if target.kind is TargetKind.STATIC_LIBRARY:
            archive_settings = ArchiveSettings(
                target=target.name, profile=profile_name, objects=tuple(objects)
            )
            actions.append(
                BuildAction(
                    kind=ActionKind.ARCHIVE,
                    target=target.name,
                    description=f"{target.name}",
                    output=output,
                    inputs=tuple(objects),
                    settings=archive_settings,
                    command=self._toolchain.archive_command(archive_settings, output),
                    expanded_command=self._toolchain.archive_command(archive_settings, output),
                )
            )
        else:
            link_settings = LinkSettings(
                target=target.name,
                profile=profile_name,
                kind=target.kind,
                objects=tuple(objects),
                libraries=self._dependency_libraries(target, identifier, profile_name),
                link_options=target.effective_link_options(profile),
                debug_info=profile.debug_info,
                import_library=self._import_library(target, identifier, profile_name),
            )
            actions.append(
                BuildAction(
                    kind=ActionKind.LINK,
                    target=target.name,
                    description=f"{target.name}",
                    output=output,
                    inputs=tuple(objects) + link_settings.libraries,
                    settings=link_settings,
                    command=self._toolchain.link_command(link_settings, output),
                    expanded_command=self._toolchain.link_command(link_settings, output),
                )
            )
        return actions

    def _effective_include_dirs(self, target: TargetModel) -> Tuple[Path, ...]:
        """Return this target's include paths plus those exported by dependencies.

        NukeBuild currently treats a target's declared ``include_dirs`` as
        public usage requirements. Consequently, a consumer receives the
        include paths of every direct and transitive dependency. Keep the
        target's own paths first, then walk dependencies in declaration order
        while de-duplicating paths without changing their order.
        """
        result: List[Path] = []
        seen: set[Path] = set()
        visited_targets: set[str] = set()

        def add_target(current: TargetModel) -> None:
            if current.name in visited_targets:
                return
            visited_targets.add(current.name)
            for directory in current.include_dirs:
                normalized = directory.resolve()
                if normalized not in seen:
                    seen.add(normalized)
                    result.append(normalized)
            for dependency_name in current.dependencies:
                add_target(self._model.targets[dependency_name])

        add_target(target)
        return tuple(result)

    def _dependency_libraries(
        self, target: TargetModel, identifier: str, profile_name: str
    ) -> Tuple[Path, ...]:
        """Link inputs contributed by a target's dependencies.

        Static libraries link by output path; shared libraries link through
        the toolchain's import library when it has one (MSVC), else their
        output path (POSIX linkers accept it directly).
        """
        libraries: List[Path] = []
        seen: set[Path] = set()
        visited_targets: set[str] = set()

        def add_dependency(dependency_name: str) -> None:
            if dependency_name in visited_targets:
                return
            visited_targets.add(dependency_name)
            dependency = self._model.targets[dependency_name]
            if (
                dependency.kind is TargetKind.SHARED_LIBRARY
                and self._toolchain.import_library_suffix
            ):
                library = (
                    self._layout.library_dir(identifier, profile_name)
                    / (dependency.name + self._toolchain.import_library_suffix)
                )
            else:
                library = self._layout.target_output(
                    identifier,
                    profile_name,
                    dependency,
                    executable_suffix=self._toolchain.executable_suffix,
                    static_suffix=self._toolchain.static_library_suffix,
                    shared_suffix=self._toolchain.shared_library_suffix,
                )
            if library not in seen:
                seen.add(library)
                libraries.append(library)
            # A library's own dependencies must follow it on linkers that
            # resolve static archives from left to right.
            for transitive_name in dependency.dependencies:
                add_dependency(transitive_name)

        for dependency_name in target.dependencies:
            add_dependency(dependency_name)
        return tuple(libraries)

    def _import_library(self, target: TargetModel, identifier: str, profile_name: str) -> Optional[Path]:
        """Where a shared library's import library goes (None when unused)."""
        if target.kind is TargetKind.SHARED_LIBRARY and self._toolchain.import_library_suffix:
            return (
                self._layout.library_dir(identifier, profile_name)
                / (target.name + self._toolchain.import_library_suffix)
            )
        return None


__all__ = ["ActionKind", "BuildAction", "BuildPlan", "BuildPlanner"]

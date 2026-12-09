"""Project data model — the validated internal project representation."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Mapping, Optional

from nukebuild.model.profile import ProfileModel
from nukebuild.model.target import TargetKind, TargetModel
from nukebuild.model.test import TestModel


@dataclass(frozen=True)
class ProjectModel:
    """The complete, validated description of a NukeBuild project.

    Built by the public API (:class:`nukebuild.Project`) and consumed by the
    graph, planner and IDE integrations. Independent of the CLI.
    """

    name: str
    version: str
    root: Path
    build_dir: Path
    targets: Mapping[str, TargetModel]
    profiles: Mapping[str, ProfileModel]
    default_profile: str
    default_target: Optional[str] = None
    tests: Mapping[str, TestModel] = field(default_factory=dict)
    toolchain: Optional[str] = None
    """Declared toolchain requirement (a :class:`~nukebuild.model.toolchain.ToolchainId`
    value), or ``None`` if the project leaves selection to the CLI/platform default.
    A requirement, never a machine-specific path — see toolchains.registry.resolve_toolchain.
    """

    @property
    def target_names(self) -> List[str]:
        return list(self.targets)

    def executables(self) -> List[str]:
        return [name for name, target in self.targets.items() if target.kind is TargetKind.EXECUTABLE]

    def profile(self, name: Optional[str] = None) -> ProfileModel:
        """Return the named profile, or the project default."""
        return self.profiles[name if name is not None else self.default_profile]

    def default_run_target(self) -> Optional[str]:
        """The target ``nukebuild run`` uses: explicit default, else first executable."""
        if self.default_target is not None:
            return self.default_target
        executables = self.executables()
        return executables[0] if executables else None


__all__ = ["ProjectModel"]

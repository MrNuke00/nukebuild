"""Target data model.

``TargetModel`` is the validated, immutable internal representation of one
build target. It contains no compiler-specific data — flags are derived from
it by the toolchain adapters at plan time.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional, Tuple

from nukebuild.model.profile import ProfileModel


class TargetKind(enum.Enum):
    """What a target produces."""

    EXECUTABLE = "executable"
    STATIC_LIBRARY = "static-library"
    SHARED_LIBRARY = "shared-library"

    @property
    def is_library(self) -> bool:
        return self in (TargetKind.STATIC_LIBRARY, TargetKind.SHARED_LIBRARY)

    @property
    def is_linkable(self) -> bool:
        """Whether another target may depend on this one."""
        return self is not TargetKind.EXECUTABLE


@dataclass(frozen=True)
class TargetProfileOverride:
    """Per-target adjustments applied on top of a profile."""

    defines: Tuple[str, ...] = ()
    compile_options: Tuple[str, ...] = ()
    link_options: Tuple[str, ...] = ()


@dataclass(frozen=True)
class TargetModel:
    """A validated build target."""

    name: str
    kind: TargetKind
    sources: Tuple[Path, ...]
    include_dirs: Tuple[Path, ...]
    defines: Tuple[str, ...]
    compile_options: Tuple[str, ...]
    link_options: Tuple[str, ...]
    dependencies: Tuple[str, ...]
    cpp_standard: Optional[str]
    profile_overrides: Mapping[str, TargetProfileOverride] = field(default_factory=dict)

    def profile_override(self, profile_name: str) -> TargetProfileOverride:
        return self.profile_overrides.get(profile_name, TargetProfileOverride())

    def effective_defines(self, profile: ProfileModel) -> Tuple[str, ...]:
        """Target defines + profile defines + per-target profile override."""
        override = self.profile_override(profile.name)
        return self.defines + profile.defines + override.defines

    def effective_compile_options(self, profile: ProfileModel) -> Tuple[str, ...]:
        override = self.profile_override(profile.name)
        return self.compile_options + profile.compile_options + override.compile_options

    def effective_link_options(self, profile: ProfileModel) -> Tuple[str, ...]:
        override = self.profile_override(profile.name)
        return self.link_options + profile.link_options + override.link_options


__all__ = ["TargetKind", "TargetModel", "TargetProfileOverride"]

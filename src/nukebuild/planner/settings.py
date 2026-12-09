"""Build-step settings — the toolchain-independent description of one step.

The planner resolves project + profile + target information into these
frozen records; toolchain adapters translate them into concrete argument
vectors. Settings never contain toolchain-specific flags (specification
§4.5/§7: keep target configuration separate from compiler command
generation).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from nukebuild.model.target import TargetKind


@dataclass(frozen=True)
class CompileSettings:
    """Everything one translation unit's compilation depends on."""

    target: str
    profile: str
    source: Path
    include_dirs: Tuple[Path, ...] = ()
    defines: Tuple[str, ...] = ()
    compile_options: Tuple[str, ...] = ()
    cpp_standard: Optional[str] = None
    optimization: Optional[str] = None
    debug_info: bool = True
    debug_runtime: bool = False


@dataclass(frozen=True)
class ArchiveSettings:
    """Inputs of one static-library archive step."""

    target: str
    profile: str
    objects: Tuple[Path, ...] = ()


@dataclass(frozen=True)
class LinkSettings:
    """Inputs of one link step (executable or shared library)."""

    target: str
    profile: str
    kind: TargetKind
    objects: Tuple[Path, ...] = ()
    libraries: Tuple[Path, ...] = ()
    link_options: Tuple[str, ...] = ()
    debug_info: bool = True
    import_library: Optional[Path] = None


__all__ = ["ArchiveSettings", "CompileSettings", "LinkSettings"]

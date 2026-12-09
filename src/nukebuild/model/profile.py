"""Build profile model.

A profile captures *intent* (optimization, debug information, debug runtime),
never toolchain-specific flags: the toolchain adapters map intent to flags
(``/O2`` vs ``-O2``, ``/MDd`` vs none). This keeps the project model
independent of any compiler, per the specification.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Dict, Optional, Tuple

OPTIMIZATION_LEVELS = ("none", "speed", "size")


@dataclass(frozen=True)
class ProfileModel:
    """A named build profile (e.g. debug, release)."""

    name: str
    optimization: Optional[str] = None
    debug_info: bool = True
    debug_runtime: bool = False
    defines: Tuple[str, ...] = ()
    compile_options: Tuple[str, ...] = ()
    link_options: Tuple[str, ...] = ()


def default_profiles() -> Dict[str, ProfileModel]:
    """The profiles every project starts with (both overridable)."""
    return {
        "debug": ProfileModel(
            name="debug",
            optimization="none",
            debug_info=True,
            debug_runtime=True,
        ),
        "release": ProfileModel(
            name="release",
            optimization="speed",
            debug_info=False,
            debug_runtime=False,
        ),
    }


def merge_profile(base: ProfileModel, *, optimization: Optional[str] = None, debug_info: Optional[bool] = None, debug_runtime: Optional[bool] = None, defines: Optional[Tuple[str, ...]] = None, compile_options: Optional[Tuple[str, ...]] = None, link_options: Optional[Tuple[str, ...]] = None) -> ProfileModel:
    """Overlay explicit values on ``base``; ``None`` keeps the base value."""
    return replace(
        base,
        optimization=base.optimization if optimization is None else optimization,
        debug_info=base.debug_info if debug_info is None else debug_info,
        debug_runtime=base.debug_runtime if debug_runtime is None else debug_runtime,
        defines=base.defines if defines is None else tuple(defines),
        compile_options=base.compile_options if compile_options is None else tuple(compile_options),
        link_options=base.link_options if link_options is None else tuple(link_options),
    )


__all__ = ["OPTIMIZATION_LEVELS", "ProfileModel", "default_profiles", "merge_profile"]

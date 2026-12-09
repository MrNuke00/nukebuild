"""Toolchain identifiers.

The identifier is the user-facing, stable name used by ``--toolchain`` and
in build directory names. It carries no behavior — behavior lives in the
toolchain adapters (``nukebuild.toolchains``).
"""

from __future__ import annotations

import enum


class ToolchainId(enum.Enum):
    """Identifies a supported C++ toolchain."""

    MSVC = "msvc"
    CLANG_CL = "clang-cl"
    CLANG = "clang"
    GCC = "gcc"

    @property
    def directory_name(self) -> str:
        """Stable directory component for build output paths."""
        return self.value


__all__ = ["ToolchainId"]

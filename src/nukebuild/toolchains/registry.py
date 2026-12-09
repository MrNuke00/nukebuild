"""Toolchain discovery, probing and resolution.

``--toolchain`` names and platform defaults are resolved here. Every probe
reports *why* a toolchain is unavailable — doctor and error messages must
explain what to install, not just fail.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import List, Optional

from nukebuild.diagnostics.errors import ToolchainError
from nukebuild.model.toolchain import ToolchainId
from nukebuild.toolchains.base import Toolchain
from nukebuild.toolchains.clang_cl import ClangClToolchain
from nukebuild.toolchains.discovery import discover_msvc
from nukebuild.toolchains.posix import ClangToolchain, GccToolchain


@dataclass
class ToolchainStatus:
    """The result of probing one toolchain."""

    identifier: ToolchainId
    available: bool
    detail: str
    toolchain: Optional[Toolchain] = None




def _probe(identifier: ToolchainId, *, force_discovery: bool = False) -> ToolchainStatus:
    try:
        if identifier is ToolchainId.MSVC:
            toolchain = discover_msvc(force_discovery=force_discovery)
        elif identifier is ToolchainId.GCC:
            toolchain = GccToolchain(force_discovery=force_discovery)
        elif identifier is ToolchainId.CLANG:
            toolchain = ClangToolchain(force_discovery=force_discovery)
        else:
            toolchain = ClangClToolchain(force_discovery=force_discovery)
    except ToolchainError as error:
        return ToolchainStatus(identifier, False, str(error), None)
    return ToolchainStatus(identifier, True, toolchain.description, toolchain)


def probe_toolchains(*, force_discovery: bool = False) -> List[ToolchainStatus]:
    """Probe every known toolchain; never raises for unavailable ones."""
    return [_probe(identifier, force_discovery=force_discovery) for identifier in ToolchainId]


def _resolve_named(name: str, *, source: str, force_discovery: bool = False) -> Toolchain:
    """Resolve a toolchain named explicitly (by a CLI flag or a project
    declaration) — shared by both ``requested`` and ``project_default`` below
    so their diagnostics stay identical in shape and only differ in wording.
    """
    try:
        identifier = ToolchainId(name)
    except ValueError:
        available = ", ".join(item.value for item in ToolchainId)
        raise ToolchainError(
            f"unknown toolchain '{name}' (available: {available})",
            tool=name,
        ) from None
    status = _probe(identifier, force_discovery=force_discovery)
    if not status.available:
        raise ToolchainError(
            f"{source} toolchain '{name}' is not available: {status.detail}",
            tool=name,
            hint="see 'nukebuild doctor' for the full environment report",
        )
    return status.toolchain  # type: ignore[return-value]


def resolve_toolchain(
    requested: Optional[str] = None,
    *,
    project_default: Optional[str] = None,
    force_discovery: bool = False,
) -> Toolchain:
    """Resolve the toolchain to build with.

    An explicit ``requested`` identifier (typically ``--toolchain``) always
    wins and must resolve or a clear :class:`ToolchainError` explains what is
    missing. Without one, ``project_default`` — the project's own declared
    ``Project(toolchain=...)`` requirement, if any — is tried the same way.
    Without either, the platform default applies: MSVC on Windows, otherwise
    the first available of GCC/Clang.
    """
    if requested is not None:
        return _resolve_named(requested, source="requested", force_discovery=force_discovery)

    if project_default is not None:
        return _resolve_named(project_default, source="project declares", force_discovery=force_discovery)

    statuses = probe_toolchains(force_discovery=force_discovery)
    if os.name == "nt":
        preferred = [ToolchainId.MSVC, ToolchainId.CLANG_CL, ToolchainId.GCC, ToolchainId.CLANG]
    else:
        preferred = [ToolchainId.GCC, ToolchainId.CLANG, ToolchainId.MSVC, ToolchainId.CLANG_CL]
    by_id = {status.identifier: status for status in statuses}
    for identifier in preferred:
        status = by_id[identifier]
        if status.available:
            return status.toolchain  # type: ignore[return-value]
    details = "\n".join(
        f"  - {status.identifier.value}: {status.detail}" for status in statuses if not status.available
    )
    raise ToolchainError(
        f"no usable C++ toolchain found on this system\n{details}",
        hint=f"install a compiler (GCC/Clang/MSVC) — python {sys.version.split()[0]}",
    )


__all__ = ["ToolchainStatus", "probe_toolchains", "resolve_toolchain"]

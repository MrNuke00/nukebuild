"""clang-cl adapter — the Clang compiler in MSVC-compatible mode.

clang-cl understands MSVC-style options (``/c /std:c++17 /D /I /Fe``), so
the adapter generates MSVC-style commands through the ``clang-cl`` driver
itself. Linking goes through ``clang-cl``'s linker forwarding (``/link``).

Support level: *implemented, not tested* — clang-cl is not available in the
development/CI environment; see the support matrix in docs/architecture.md.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Optional, Tuple

from nukebuild.diagnostics.errors import ToolchainError
from nukebuild.executor.process import subprocess_run
from nukebuild.model.target import TargetKind
from nukebuild.model.toolchain import ToolchainId
from nukebuild.planner.settings import ArchiveSettings, CompileSettings, LinkSettings
from nukebuild.toolchains.base import (
    CompileCommand,
    DependencyCapture,
    DependencyCaptureStyle,
    Toolchain,
)
from nukebuild.toolchains.discovery import discover_llvm_driver, discover_msvc
from nukebuild.toolchains.msvc import _DEFAULT_LINK_LIBRARIES

_CLANG_VERSION = re.compile(r"(\d+\.\d+(?:\.\d+)?)")


class ClangClToolchain(Toolchain):
    """The clang-cl adapter (MSVC-compatible command line)."""

    def __init__(
        self,
        compiler_path: Optional[Path] = None,
        *,
        force_discovery: bool = False,
    ) -> None:
        if compiler_path is not None:
            self._compiler = Path(compiler_path)
            if not self._compiler.is_file():
                raise ToolchainError(f"compiler not found: {self._compiler}", tool=str(self._compiler))
        else:
            self._compiler = discover_llvm_driver(
                "clang-cl", cache_key="clang-cl", force_discovery=force_discovery
            )
        self._version: Optional[str] = None
        self._msvc_environment: Optional[Dict[str, str]] = None
        self._force_discovery = force_discovery

    # -- identification ------------------------------------------------------

    @property
    def identifier(self) -> ToolchainId:
        return ToolchainId.CLANG_CL

    @property
    def description(self) -> str:
        return f"clang-cl {self.version_string} ({self._compiler})"

    @property
    def version_string(self) -> str:
        if self._version is None:
            try:
                completed = subprocess_run(
                    [str(self._compiler), "--version"],
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=30,
                )
                if completed.returncode != 0:
                    detail = (completed.stderr or completed.stdout).strip()
                    raise ToolchainError(
                        f"clang-cl --version failed with exit code {completed.returncode}: {detail}",
                        tool=str(self._compiler),
                    )
                match = _CLANG_VERSION.search(completed.stdout + "\n" + completed.stderr)
                self._version = match.group(1) if match else "unknown"
            except (OSError, subprocess.TimeoutExpired) as error:
                raise ToolchainError(f"failed to query clang-cl version: {error}", tool=str(self._compiler)) from error
        return self._version

    # -- capability detection --------------------------------------------------

    @property
    def compiler_executable(self) -> Optional[Path]:
        return self._compiler

    def system_include_dirs(self) -> Tuple[Path, ...]:
        """VC + SDK includes when MSVC is discoverable, else clang-cl's own."""
        try:
            msvc = discover_msvc(force_discovery=self._force_discovery)
            installation = msvc.installation
            sdk = msvc.windows_sdk
            return (installation.vc_tools_dir / "include", *sdk.include_dirs)
        except ToolchainError:
            return ()

    # -- commands -------------------------------------------------------------

    def compile_command(self, settings: CompileSettings, output: Path) -> CompileCommand:
        argv = [str(self._compiler), "/nologo", "/c", "/EHsc"]
        if settings.optimization == "speed":
            argv.append("/O2")
        elif settings.optimization == "size":
            argv.append("/O1")
        elif settings.optimization == "none":
            argv.append("/Od")
        if settings.debug_info:
            argv.append("/Z7")
        if settings.cpp_standard:
            argv.append(f"/std:c++{settings.cpp_standard}")
        for define in settings.defines:
            argv.extend(["/D", define])
        for directory in settings.include_dirs:
            argv.extend(["/I", str(directory)])
        argv.extend(settings.compile_options)
        argv.extend(["/showIncludes"])
        # /Fo requires its path directly concatenated, like /Fe below — no
        # space, no separate argv token (see MsvcToolchain.compile_command
        # for the full explanation of why a separate token is wrong).
        argv.append(f"/Fo{output}")
        argv.append(str(settings.source))
        return CompileCommand(argv=tuple(argv))

    def archive_command(self, settings: ArchiveSettings, output: Path) -> Tuple[str, ...]:
        librarian = self._find_librarian()
        argv = [str(librarian), "/NOLOGO", f"/OUT:{output}"]
        argv.extend(str(obj) for obj in settings.objects)
        return tuple(argv)

    def link_command(self, settings: LinkSettings, output: Path) -> Tuple[str, ...]:
        argv = [str(self._compiler), "/nologo"]
        argv.extend(str(obj) for obj in settings.objects)
        argv.extend(str(library) for library in settings.libraries)
        argv.extend(_DEFAULT_LINK_LIBRARIES)
        argv.extend(settings.link_options)
        argv.append(f"/Fe{output}")
        argv.append("/link")
        if settings.kind is TargetKind.EXECUTABLE:
            argv.extend(["/SUBSYSTEM:CONSOLE", "/MACHINE:X64"])
        if settings.debug_info:
            argv.append("/DEBUG")
        return tuple(argv)

    def dependency_capture(self, settings: CompileSettings, output: Path) -> DependencyCapture:
        # clang-cl's /showIncludes output is not localized (unlike cl.exe's),
        # which makes stdout parsing reliable for this adapter.
        return DependencyCapture(style=DependencyCaptureStyle.SHOW_INCLUDES)

    def environment(self) -> Dict[str, str]:
        if self._msvc_environment is None:
            self._msvc_environment = {}
            try:
                self._msvc_environment = discover_msvc(
                    force_discovery=self._force_discovery
                ).environment()
            except ToolchainError:
                # clang-cl can still compile with its bundled headers; linking
                # Windows targets needs the SDK, reported by validate().
                self._msvc_environment = {}
        return dict(self._msvc_environment)

    def validate(self) -> None:
        if not self._compiler.is_file():
            raise ToolchainError(
                f"compiler not found: {self._compiler}", tool=str(self._compiler)
            )
        # clang-cl's Windows driver syntax alone is not a complete Windows
        # toolchain: compilation/linking also needs VC headers and Windows SDK
        # libraries. An active Developer Prompt is accepted as an alternative
        # to NukeBuild's own MSVC discovery.
        if os.name == "nt":
            environment = self.environment()
            include = environment.get("INCLUDE") or os.environ.get("INCLUDE")
            libraries = environment.get("LIB") or os.environ.get("LIB")
            if not include or not libraries:
                raise ToolchainError(
                    "clang-cl was found, but no usable MSVC/Windows SDK environment is available",
                    tool="clang-cl",
                    hint=(
                        "install the Visual Studio C++ workload and Windows SDK, or run "
                        "NukeBuild from a configured x64 Developer Prompt"
                    ),
                )
        try:
            completed = subprocess_run(
                [str(self._compiler), "--version"],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ToolchainError(f"clang-cl cannot be executed: {error}", tool=str(self._compiler)) from error
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout).strip()
            raise ToolchainError(
                f"clang-cl validation failed (exit code {completed.returncode}): {detail}",
                tool=str(self._compiler),
            )
        self._find_librarian()

    # -- internals -------------------------------------------------------------

    def _find_librarian(self) -> Path:
        for name in ("llvm-lib", "lib"):
            for suffix in ("", ".exe", ".cmd", ".bat"):
                sibling = self._compiler.parent / f"{name}{suffix}"
                if sibling.is_file():
                    return sibling
            found = shutil.which(name)
            if found:
                return Path(found)
        raise ToolchainError(
            "no librarian found (llvm-lib or lib)", tool="llvm-lib"
        )


__all__ = ["ClangClToolchain"]

"""GCC and Clang toolchains (POSIX-style command line).

Shared behavior lives in :class:`PosixToolchain`; the concrete adapters only
choose their compiler names and identifiers. Discovery uses PATH lookup
(``shutil.which``) — unlike MSVC, these compilers are conventionally on PATH.

Capability detection (version, system include directories) queries the
compiler driver itself and is cached: discovery stays a pure lookup, and
capabilities are learned only when needed.

``debug_runtime`` (MSVC's ``/MDd``) has no GCC/Clang equivalent and is
deliberately ignored here — documented, not silently mapped to something
unrelated.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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

_VERSION_PATTERN = re.compile(r"(\d+\.\d+(?:\.\d+)?)")

_SYSTEM_INCLUDE_START = "#include <...> search starts here:"
_SYSTEM_INCLUDE_END = "End of search list."


class PosixToolchain(Toolchain):
    """Base for GCC/Clang-style toolchains: one compiler driver does everything."""

    _compiler_name = ""
    _identifier: ToolchainId = ToolchainId.GCC

    _archiver_names = ("ar",)

    def __init__(self, compiler_path: Optional[Path] = None) -> None:
        if compiler_path is not None:
            self._compiler = Path(compiler_path)
            if not self._compiler.is_file():
                raise ToolchainError(
                    f"compiler not found: {self._compiler}", tool=str(self._compiler)
                )
        else:
            self._compiler = self._which(self._compiler_name)
        self._version: Optional[str] = None
        self._system_includes: Optional[List[Path]] = None

    # -- discovery ----------------------------------------------------------

    @staticmethod
    def _which(name: str) -> Path:
        found = shutil.which(name)
        if not found:
            raise ToolchainError(
                f"compiler '{name}' not found on PATH",
                tool=name,
                hint="install the compiler or pass an explicit path",
            )
        return Path(found)

    @property
    def compiler_path(self) -> Path:
        return self._compiler

    # -- identification -----------------------------------------------------

    @property
    def identifier(self) -> ToolchainId:
        return self._identifier

    @property
    def description(self) -> str:
        return f"{self.identifier.value} {self.version_string} ({self._compiler})"

    # -- capability detection -------------------------------------------------

    @property
    def version_string(self) -> str:
        if self._version is None:
            self._version = self._detect_version()
        return self._version

    @property
    def compiler_executable(self) -> Optional[Path]:
        return self._compiler

    def _detect_version(self) -> str:
        try:
            completed = subprocess_run(
                [str(self._compiler), "--version"],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except OSError as error:
            raise ToolchainError(
                f"failed to run {self._compiler} --version: {error}", tool=str(self._compiler)
            ) from error
        if completed.returncode != 0:
            raise ToolchainError(
                f"{self._compiler} --version failed with exit code {completed.returncode}",
                tool=str(self._compiler),
            )
        match = _VERSION_PATTERN.search(completed.stdout.splitlines()[0] if completed.stdout else "")
        return match.group(1) if match else "unknown"

    def system_include_dirs(self) -> Tuple[Path, ...]:
        """System header directories, asked from the compiler driver.

        Runs ``<compiler> -E -xc++ -v -`` and parses the driver's own
        ``#include <...> search starts here:`` report — the same source of
        truth clangd uses. Results are cached per toolchain instance.
        """
        if self._system_includes is None:
            self._system_includes = self._query_system_include_dirs()
        return tuple(self._system_includes)

    def _query_system_include_dirs(self) -> List[Path]:
        try:
            completed = subprocess_run(
                [str(self._compiler), "-E", "-xc++", "-v", "-"],
                input="",
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        return parse_system_include_report(completed.stderr + "\n" + completed.stdout)

    # -- commands -------------------------------------------------------------

    def compile_command(self, settings: CompileSettings, output: Path) -> CompileCommand:
        argv = list(self.compile_command_argv(settings, output))
        capture = self.dependency_capture(settings, output)
        argv.extend(["-MMD", "-MF", str(capture.path)])
        return CompileCommand(argv=tuple(argv))

    def compile_command_argv(self, settings: CompileSettings, output: Path) -> Tuple[str, ...]:
        argv = [str(self._compiler), "-c", str(settings.source), "-o", str(output)]
        if settings.optimization == "speed":
            argv.append("-O2")
        elif settings.optimization == "size":
            argv.append("-Os")
        elif settings.optimization == "none":
            argv.append("-O0")
        if settings.debug_info:
            argv.append("-g")
        if settings.cpp_standard:
            argv.append(f"-std=c++{settings.cpp_standard}")
        for directory in settings.include_dirs:
            argv.extend(["-I", str(directory)])
        for define in settings.defines:
            argv.append(f"-D{define}")
        argv.extend(settings.compile_options)
        return tuple(argv)

    def archive_command(self, settings: ArchiveSettings, output: Path) -> Tuple[str, ...]:
        ar = self._find_companion(*self._archiver_names)
        argv = [str(ar), "rcs", str(output)]
        argv.extend(str(obj) for obj in settings.objects)
        return tuple(argv)

    def link_command(self, settings: LinkSettings, output: Path) -> Tuple[str, ...]:
        argv = [str(self._compiler), "-o", str(output)]
        if settings.kind is TargetKind.SHARED_LIBRARY:
            argv.append("-shared")
            if settings.import_library is not None:
                argv.append(f"-Wl,--out-implib,{settings.import_library}")
        argv.extend(str(obj) for obj in settings.objects)
        argv.extend(str(library) for library in settings.libraries)
        if any(str(library).endswith(".so") for library in settings.libraries):
            # Executables that link sibling shared libraries find them at
            # runtime next to themselves ($ORIGIN), without requiring users
            # to set LD_LIBRARY_PATH.
            argv.append("-Wl,-rpath,$ORIGIN")
        argv.extend(settings.link_options)
        return tuple(argv)

    def dependency_capture(self, settings: CompileSettings, output: Path) -> DependencyCapture:
        return DependencyCapture(
            style=DependencyCaptureStyle.DEPFILE,
            path=output.with_suffix(output.suffix + ".d"),
        )

    def environment(self) -> Dict[str, str]:
        return {}

    def validate(self) -> None:
        if not self._compiler.is_file():
            raise ToolchainError(
                f"compiler not found: {self._compiler}", tool=str(self._compiler)
            )

    # -- internals -------------------------------------------------------------

    def _find_companion(self, *names: str) -> Path:
        """Locate a companion tool next to the compiler, then on PATH."""
        for name in names:
            suffixes = ("", ".exe", ".cmd", ".bat")
            for suffix in suffixes:
                sibling = self._compiler.parent / f"{name}{suffix}"
                if sibling.is_file():
                    return sibling
            found = shutil.which(name)
            if found:
                return Path(found)
        requested = " or ".join(names)
        raise ToolchainError(f"required tool '{requested}' not found", tool=requested)


def parse_system_include_report(report: str) -> List[Path]:
    """Extract the system include directories from a ``-v`` preprocessing report."""
    directories: List[Path] = []
    inside = False
    for line in report.splitlines():
        stripped = line.strip()
        if stripped == _SYSTEM_INCLUDE_START:
            inside = True
            continue
        if stripped == _SYSTEM_INCLUDE_END:
            break
        if inside and stripped:
            directories.append(Path(stripped))
    return directories


class GccToolchain(PosixToolchain):
    """The GCC adapter (``g++``), including MinGW-w64 on Windows."""

    _compiler_name = "g++"
    _identifier = ToolchainId.GCC
    _archiver_names = ("gcc-ar", "ar")

    def __init__(self, compiler_path: Optional[Path] = None, *, force_discovery: bool = False) -> None:
        if compiler_path is None:
            from nukebuild.toolchains.discovery import discover_gcc_driver

            compiler_path = discover_gcc_driver(force_discovery=force_discovery)
        super().__init__(compiler_path=compiler_path)
        self._target_triple: Optional[str] = None
        self._sysroot: Optional[Path] = None
        self._archiver_path: Optional[Path] = None

    @property
    def executable_suffix(self) -> str:
        """Return the native executable suffix for this GCC target."""
        triple = self.target_triple.lower()
        return ".exe" if any(token in triple for token in ("mingw", "windows", "msys")) else ""

    @property
    def shared_library_suffix(self) -> str:
        """Return the native shared-library suffix for this GCC target."""
        triple = self.target_triple.lower()
        return ".dll" if any(token in triple for token in ("mingw", "windows", "msys")) else ".so"

    @property
    def import_library_suffix(self) -> str:
        """MinGW emits a GNU import archive alongside each shared DLL."""
        triple = self.target_triple.lower()
        return ".dll.a" if any(token in triple for token in ("mingw", "windows", "msys")) else ""

    @property
    def target_triple(self) -> str:
        """GCC's configured compilation target, e.g. x86_64-w64-mingw32."""
        if self._target_triple is None:
            self._target_triple = self._query_driver_value("-dumpmachine")
        return self._target_triple

    @property
    def sysroot(self) -> Optional[Path]:
        """Configured GCC sysroot, or None when the driver uses its default."""
        if self._sysroot is None:
            value = self._query_driver_value("-print-sysroot")
            self._sysroot = Path(value) if value else Path()
        return self._sysroot if str(self._sysroot) not in ("", ".") else None

    @property
    def architecture(self) -> str:
        """Best-effort architecture derived from GCC's target triple."""
        machine = self.target_triple.split("-", 1)[0].lower()
        aliases = {
            "amd64": "x86_64", "x64": "x86_64", "i386": "x86",
            "i486": "x86", "i586": "x86", "i686": "x86",
            "aarch64": "arm64", "arm64": "arm64",
        }
        return aliases.get(machine, machine or "unknown")

    def _query_driver_value(self, option: str) -> str:
        try:
            completed = subprocess_run(
                [str(self._compiler), option], capture_output=True, text=True,
                errors="replace", timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            return ""
        if completed.returncode != 0:
            return ""
        return completed.stdout.strip()

    def validate(self) -> None:
        super().validate()
        try:
            completed = subprocess_run(
                [str(self._compiler), "--version"], capture_output=True,
                text=True, errors="replace", timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ToolchainError(
                f"GCC compiler cannot be executed: {error}", tool=str(self._compiler)
            ) from error
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout).strip()
            raise ToolchainError(
                f"GCC compiler validation failed (exit code {completed.returncode}): {detail}",
                tool=str(self._compiler),
            )
        # GCC's ar supports `rcs` and is required for static-library targets.
        self._archiver_path = self._find_companion(*self._archiver_names)

    @property
    def archiver_path(self) -> Path:
        if self._archiver_path is None:
            self._archiver_path = self._find_companion(*self._archiver_names)
        return self._archiver_path

    def archive_command(self, settings: ArchiveSettings, output: Path) -> Tuple[str, ...]:
        ar = self.archiver_path
        argv = [str(ar), "rcs", str(output)]
        argv.extend(str(obj) for obj in settings.objects)
        return tuple(argv)


class ClangToolchain(PosixToolchain):
    """The Clang adapter (``clang++``), with persistent LLVM discovery."""

    _compiler_name = "clang++"
    _identifier = ToolchainId.CLANG
    _archiver_names = ("llvm-ar", "ar")

    def __init__(self, compiler_path: Optional[Path] = None, *, force_discovery: bool = False) -> None:
        if compiler_path is None:
            from nukebuild.toolchains.discovery import discover_llvm_driver

            compiler_path = discover_llvm_driver(
                "clang++", cache_key="clang", force_discovery=force_discovery
            )
        super().__init__(compiler_path=compiler_path)
        self._target_triple: Optional[str] = None

    def _query_driver_value(self, option: str) -> str:
        try:
            completed = subprocess_run(
                [str(self._compiler), option], capture_output=True, text=True,
                errors="replace", timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            return ""
        if completed.returncode != 0:
            return ""
        return completed.stdout.strip()

    @property
    def target_triple(self) -> str:
        """Clang's configured target, used to select native output suffixes."""
        if self._target_triple is None:
            self._target_triple = self._query_driver_value("-dumpmachine")
        return self._target_triple

    @property
    def executable_suffix(self) -> str:
        triple = self.target_triple.lower()
        return ".exe" if any(token in triple for token in ("mingw", "windows", "msys")) else ""

    @property
    def shared_library_suffix(self) -> str:
        triple = self.target_triple.lower()
        return ".dll" if any(token in triple for token in ("mingw", "windows", "msys")) else ".so"

    def validate(self) -> None:
        super().validate()
        try:
            completed = subprocess_run(
                [str(self._compiler), "--version"],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ToolchainError(f"Clang compiler cannot be executed: {error}", tool=str(self._compiler)) from error
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout).strip()
            raise ToolchainError(
                f"Clang compiler validation failed (exit code {completed.returncode}): {detail}",
                tool=str(self._compiler),
            )
        self._find_companion(*self._archiver_names)


__all__ = ["ClangToolchain", "GccToolchain", "PosixToolchain", "parse_system_include_report"]

"""MSVC toolchain: discovery, environment construction and command generation.

Discovery uses *supported mechanisms only* (specification §4.5):

1. If the environment was already initialized by a VS developer prompt
   (``VCToolsInstallDir`` is set), that toolset is used directly.
2. Otherwise ``vswhere.exe`` — the official Visual Studio setup query tool,
   found under ``…\\Microsoft Visual Studio\\Installer`` — enumerates
   installations with the C++ workload, and the newest MSVC toolset
   (``VC/Tools/MSVC/<version>``) wins.

``cl.exe`` is never assumed to be on PATH. INCLUDE/LIB are constructed for
child processes so NukeBuild works from any shell, including cmd and
PowerShell without running ``vcvars``.

Compiler identity in incremental fingerprints is the *toolset version*
(the ``VC/Tools/MSVC/<version>`` folder), which is stable and unique per
compiler release.

Validation: this adapter is covered by both the simulated-MSVC test
suite (stub tools over a synthetic VS layout) and a real-Windows integration
test. The real test exercises vswhere discovery, Windows SDK discovery,
compilation, linking, executable execution, and incremental no-op builds.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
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
    ResponseFile,
    Toolchain,
)

_VSWHERE_QUERY = [
    "-all",
    "-products",
    "*",
    "-requires",
    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
    "-format",
    "json",
    "-utf8",
]

# Default libraries linked into every executable/shared library, matching the
# Visual Studio project defaults. Resolved through the constructed LIB env.
_DEFAULT_LINK_LIBRARIES = (
    "kernel32.lib",
    "user32.lib",
    "gdi32.lib",
    "winspool.lib",
    "comdlg32.lib",
    "advapi32.lib",
    "shell32.lib",
    "ole32.lib",
    "oleaut32.lib",
    "uuid.lib",
    "odbc32.lib",
    "odbccp32.lib",
)

_CPP_STANDARD_MAP = {
    "14": "c++14",
    "17": "c++17",
    "20": "c++20",
    "23": "c++latest",  # documented: MSVC maps 23 to c++latest until /std:c++23 ships
    "latest": "c++latest",
}


def _version_key(version: str) -> tuple:
    """Numeric sort key for dotted versions (14.40.33811, 10.0.22621.0, ...)."""
    parts = []
    for part in version.strip().split("."):
        if part.isdigit():
            parts.append(int(part))
        else:
            match = re.match(r"(\d+)", part)
            parts.append(int(match.group(1)) if match else 0)
    return tuple(parts)


@dataclass(frozen=True)
class MsvcInstallation:
    """A located MSVC toolset.

    ``arch`` is the host/target architecture directory actually selected
    under ``bin/Hostx64/<arch>`` (see :class:`MsvcLocator`). Every current
    caller uses the default ``"x64"`` — NukeBuild does not yet generate
    ``x86``/``ARM64`` commands (``/MACHINE:X64`` and the SDK/VC library
    directories are still x64-only; see docs/architecture.md). The field
    exists so discovery results are honest about what was actually found,
    and so a mismatch against an active Developer Prompt can be detected
    (see ``MsvcLocator._from_developer_environment``).
    """

    installation_path: Path
    display_name: str
    vc_tools_dir: Path
    toolset_version: str
    cl_path: Path
    linker_path: Path
    librarian_path: Path
    arch: str = "x64"

    @property
    def bin_dir(self) -> Path:
        return self.cl_path.parent


@dataclass(frozen=True)
class WindowsSdk:
    """A located Windows 10/11 SDK."""

    version: str
    include_root: Path
    lib_root: Path

    @property
    def include_dirs(self) -> List[Path]:
        names = ("ucrt", "shared", "um", "winrt", "cppwinrt")
        return [self.include_root / name for name in names if (self.include_root / name).is_dir()]

    @property
    def lib_dirs(self) -> List[Path]:
        names = ("ucrt", "um")
        directories = []
        for name in names:
            base = self.lib_root / name
            candidate = base / "x64"
            if candidate.is_dir():
                directories.append(candidate)
        return directories


class MsvcLocator:
    """Locates MSVC installations and the Windows SDK.

    Every root is a constructor parameter (with sensible Windows defaults)
    so discovery is fully testable on any platform.
    """

    def __init__(
        self,
        *,
        program_files: Optional[Path] = None,
        windows_kits_root: Optional[Path] = None,
        vswhere_path: Optional[Path] = None,
        arch: str = "x64",
    ) -> None:
        self._program_files = program_files or Path(
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        )
        self._windows_kits_root = windows_kits_root or Path(
            os.environ.get("WindowsSdkDir", str(self._program_files / "Windows Kits" / "10"))
        )
        self._vswhere_path = vswhere_path or (
            self._program_files / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
        )
        self._arch = arch

    # -- public API ----------------------------------------------------------

    def locate(self) -> MsvcInstallation:
        """Locate the best MSVC installation (developer env first, then vswhere)."""
        from_env = self._from_developer_environment()
        if from_env is not None:
            return from_env
        installations = self.find_installations()
        if not installations:
            raise ToolchainError(
                "no MSVC toolset found",
                tool="vswhere",
                hint=(
                    "install Visual Studio with the "
                    "'Desktop development with C++' workload, or run NukeBuild "
                    "from a VS developer prompt"
                ),
            )
        return max(installations, key=lambda item: _version_key(item.toolset_version))

    def find_installations(self) -> List[MsvcInstallation]:
        """All installations with an MSVC toolset, via vswhere."""
        vswhere = self._vswhere_path
        if not vswhere.is_file():
            raise ToolchainError(
                f"vswhere.exe not found at {vswhere}",
                tool="vswhere",
                hint=(
                    "install Visual Studio with the "
                    "'Desktop development with C++' workload "
                    "(vswhere ships with the Visual Studio installer)"
                ),
            )
        try:
            completed = subprocess_run(
                [str(vswhere), *_VSWHERE_QUERY],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except OSError as error:
            raise ToolchainError(f"failed to run vswhere: {error}", tool="vswhere") from error
        if completed.returncode != 0:
            raise ToolchainError(
                f"vswhere failed with exit code {completed.returncode}: {completed.stderr.strip()}",
                tool="vswhere",
            )
        try:
            entries = json.loads(completed.stdout)
        except ValueError as error:
            raise ToolchainError(f"vswhere produced invalid JSON: {error}", tool="vswhere") from error
        if not isinstance(entries, list):
            raise ToolchainError("vswhere returned an unexpected JSON document (expected a list)", tool="vswhere")

        installations: List[MsvcInstallation] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            raw_path = entry.get("installationPath")
            if not isinstance(raw_path, str) or not raw_path.strip():
                continue
            display_name = entry.get("displayName")
            if not isinstance(display_name, str) or not display_name.strip():
                display_name = "Visual Studio"
            installation = self._installation_from_path(Path(raw_path), display_name)
            if installation is not None:
                installations.append(installation)
        return installations

    def find_windows_sdk(self) -> WindowsSdk:
        """Locate the newest Windows 10/11 SDK."""
        include_root = self._windows_kits_root / "Include"
        valid_sdks: List[WindowsSdk] = []
        if include_root.is_dir():
            for child in include_root.iterdir():
                if not child.is_dir():
                    continue
                sdk = WindowsSdk(
                    version=child.name,
                    include_root=child,
                    lib_root=self._windows_kits_root / "Lib" / child.name,
                )
                required_includes = ("ucrt", "shared", "um")
                required_libraries = ("ucrt", "um")
                if not all((child / name).is_dir() for name in required_includes):
                    continue
                if not all((sdk.lib_root / name / "x64").is_dir() for name in required_libraries):
                    continue
                valid_sdks.append(sdk)
        if not valid_sdks:
            raise ToolchainError(
                f"no complete Windows 10/11 SDK found under {self._windows_kits_root}",
                tool="Windows SDK",
                hint=(
                    "install or repair the Windows 10/11 SDK component; NukeBuild "
                    "requires UCRT, shared and UM headers plus x64 UCRT/UM libraries"
                ),
            )
        return max(valid_sdks, key=lambda sdk: _version_key(sdk.version))

    # -- internals -----------------------------------------------------------

    def _from_developer_environment(self) -> Optional[MsvcInstallation]:
        tools_dir = os.environ.get("VCToolsInstallDir")
        if not tools_dir:
            return None
        target_arch = os.environ.get("VSCMD_ARG_TGT_ARCH")
        if target_arch and target_arch != self._arch:
            raise ToolchainError(
                f"active Developer Prompt targets '{target_arch}', but NukeBuild "
                f"currently only supports '{self._arch}' MSVC builds",
                tool="cl.exe",
                hint=(
                    f"open an {self._arch} Developer/Native Tools Command Prompt for "
                    "VS 2019/2022, or select a different toolchain"
                ),
            )
        try:
            vc_tools_dir = Path(tools_dir).expanduser().resolve()
            installation_path = vc_tools_dir.parents[3]
        except (OSError, IndexError):
            return None
        return self._installation_from_toolset_path(
            installation_path, vc_tools_dir, "Developer Prompt environment"
        )

    def _installation_from_path(
        self, installation_path: Path, display_name: str
    ) -> Optional[MsvcInstallation]:
        try:
            installation_path = installation_path.resolve()
        except OSError:
            return None
        if not installation_path.is_dir():
            return None
        tools_root = installation_path / "VC" / "Tools" / "MSVC"
        if not tools_root.is_dir():
            return None
        versions = sorted(
            (child for child in tools_root.iterdir() if child.is_dir()),
            key=lambda child: _version_key(child.name),
            reverse=True,
        )
        for vc_tools_dir in versions:
            installation = self._installation_from_toolset_path(
                installation_path, vc_tools_dir, display_name
            )
            if installation is not None:
                return installation
        return None

    def _installation_from_toolset_path(
        self, installation_path: Path, vc_tools_dir: Path, display_name: str
    ) -> Optional[MsvcInstallation]:
        """Validate one exact toolset directory without silently changing versions."""
        bin_dir = vc_tools_dir / "bin" / "Hostx64" / self._arch
        cl_path = bin_dir / "cl.exe"
        linker_path = bin_dir / "link.exe"
        librarian_path = bin_dir / "lib.exe"
        if not all(path.is_file() for path in (cl_path, linker_path, librarian_path)):
            return None
        if not (vc_tools_dir / "include").is_dir() or not (vc_tools_dir / "lib" / "x64").is_dir():
            return None
        return MsvcInstallation(
            installation_path=installation_path,
            display_name=display_name,
            vc_tools_dir=vc_tools_dir,
            toolset_version=vc_tools_dir.name,
            cl_path=cl_path,
            linker_path=linker_path,
            librarian_path=librarian_path,
            arch=self._arch,
        )


class MsvcToolchain(Toolchain):
    """The MSVC adapter: cl.exe / lib.exe / link.exe with a constructed environment."""

    def __init__(
        self,
        installation: MsvcInstallation,
        sdk: WindowsSdk,
        *,
        response_threshold: int = 8000,
    ) -> None:
        self._installation = installation
        self._sdk = sdk
        self._response_threshold = response_threshold

    @property
    def identifier(self) -> ToolchainId:
        return ToolchainId.MSVC

    @property
    def description(self) -> str:
        return f"MSVC {self._installation.toolset_version} ({self._installation.display_name})"

    @property
    def version_string(self) -> str:
        return self._installation.toolset_version

    @property
    def installation(self) -> MsvcInstallation:
        """The validated MSVC installation selected by discovery."""
        return self._installation

    @property
    def windows_sdk(self) -> WindowsSdk:
        """The Windows SDK selected alongside the MSVC installation."""
        return self._sdk

    @property
    def windows_sdk_version(self) -> str:
        """The located Windows SDK version (for IDE integration)."""
        return self._sdk.version

    # -- capability detection --------------------------------------------------

    @property
    def compiler_executable(self) -> Optional[Path]:
        return self._installation.cl_path

    def system_include_dirs(self) -> Tuple[Path, ...]:
        """VC + Windows SDK include directories (exactly what INCLUDE gets)."""
        return (self._installation.vc_tools_dir / "include", *self._sdk.include_dirs)

    # -- commands --------------------------------------------------------------

    def compile_command(self, settings: CompileSettings, output: Path) -> CompileCommand:
        argv: List[str] = [str(self._installation.cl_path), "/nologo", "/c", "/EHsc"]
        if settings.optimization == "speed":
            argv.append("/O2")
        elif settings.optimization == "size":
            argv.append("/O1")
        elif settings.optimization == "none":
            argv.append("/Od")
        if settings.debug_info:
            argv.extend(["/Zi", "/FS"])
        argv.append("/MDd" if settings.debug_runtime else "/MD")
        if settings.cpp_standard:
            argv.append(f"/std:{_CPP_STANDARD_MAP[settings.cpp_standard]}")
        for define in settings.defines:
            argv.extend(["/D", define])
        for directory in settings.include_dirs:
            argv.extend(["/I", str(directory)])
        argv.extend(settings.compile_options)
        capture_path = output.with_suffix(output.suffix + ".deps.json")
        argv.extend(["/sourceDependencies", str(capture_path)])
        # /Fo (like /Fe, /Fd, /Fp) requires its path directly concatenated —
        # no space, no separate argv token. A separate token is parsed as an
        # unrelated extra source file (MSVC warning D9027) and silently
        # ignored, while cl falls back to its own default object naming.
        argv.append(f"/Fo{output}")
        argv.append(str(settings.source))

        response_files = self._maybe_response_file(argv, output)
        return CompileCommand(argv=tuple(argv), response_files=response_files)

    def archive_command(self, settings: ArchiveSettings, output: Path) -> Tuple[str, ...]:
        argv = [str(self._installation.librarian_path), "/NOLOGO", f"/OUT:{output}"]
        argv.extend(str(obj) for obj in settings.objects)
        return tuple(argv)

    def link_command(self, settings: LinkSettings, output: Path) -> Tuple[str, ...]:
        argv = [str(self._installation.linker_path), "/NOLOGO"]
        if settings.kind is TargetKind.SHARED_LIBRARY:
            argv.append("/DLL")
            if settings.import_library is not None:
                argv.append(f"/IMPLIB:{settings.import_library}")
        if settings.debug_info:
            argv.append("/DEBUG")
        argv.extend(["/SUBSYSTEM:CONSOLE", "/MACHINE:X64"])
        argv.extend(str(obj) for obj in settings.objects)
        argv.extend(str(library) for library in settings.libraries)
        argv.extend(_DEFAULT_LINK_LIBRARIES)
        argv.extend(settings.link_options)
        argv.append(f"/OUT:{output}")
        return tuple(argv)

    def dependency_capture(self, settings: CompileSettings, output: Path) -> DependencyCapture:
        return DependencyCapture(
            style=DependencyCaptureStyle.SOURCE_DEPENDENCIES,
            path=output.with_suffix(output.suffix + ".deps.json"),
        )

    def environment(self) -> Dict[str, str]:
        """Build a child-process environment without mutating ``os.environ``.

        The variables mirror the core MSVC/Windows SDK environment expected by
        command-line tools. Existing PATH entries are retained after the
        selected toolchain entries, with duplicates removed in stable order.
        """
        include = [self._installation.vc_tools_dir / "include", *self._sdk.include_dirs]
        lib = [self._installation.vc_tools_dir / "lib" / "x64", *self._sdk.lib_dirs]

        path_entries = [self._installation.bin_dir]
        sdk_bin = self._sdk.lib_root.parent.parent / "bin" / self._sdk.version / "x64"
        if sdk_bin.is_dir():
            path_entries.append(sdk_bin)
        path_entries.extend(Path(entry) for entry in os.environ.get("PATH", "").split(os.pathsep) if entry)
        unique_path: List[str] = []
        seen = set()
        for entry in path_entries:
            value = os.path.normcase(os.path.normpath(str(entry)))
            if value not in seen:
                seen.add(value)
                unique_path.append(str(entry))

        sdk_root = self._sdk.include_root.parent.parent
        return {
            "INCLUDE": os.pathsep.join(str(directory) for directory in include),
            "LIB": os.pathsep.join(str(directory) for directory in lib),
            "PATH": os.pathsep.join(unique_path),
            "VCToolsInstallDir": str(self._installation.vc_tools_dir) + os.sep,
            "WindowsSdkDir": str(sdk_root) + os.sep,
            "WindowsSDKVersion": self._sdk.version + os.sep,
            "UCRTVersion": self._sdk.version + os.sep,
            "UniversalCRTSdkDir": str(sdk_root) + os.sep,
        }

    def validate(self) -> None:
        installation = self._installation
        for tool in (installation.cl_path, installation.linker_path, installation.librarian_path):
            if not tool.is_file():
                raise ToolchainError(f"MSVC tool not found: {tool}", tool=str(tool))

    # -- internals -----------------------------------------------------------

    def _maybe_response_file(self, argv: List[str], output: Path) -> Tuple[ResponseFile, ...]:
        """Move arguments into an @response file when the command line is long.

        Windows' CreateProcess limit is 32 767 characters; the threshold is
        deliberately conservative. The response file sits next to the object
        file inside the managed build directory.
        """
        length = sum(len(part) + 1 for part in argv)
        if length <= self._response_threshold:
            return ()
        middle = argv[1:-1]  # everything between cl.exe and the source file
        response_path = output.with_suffix(output.suffix + ".rsp")
        rewritten = [argv[0], f"@{response_path}", argv[-1]]
        argv[:] = rewritten
        return (ResponseFile(path=response_path, arguments=tuple(middle)),)


__all__ = ["MsvcInstallation", "MsvcLocator", "MsvcToolchain", "WindowsSdk"]

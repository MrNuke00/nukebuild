"""The toolchain abstraction — the single seam for compiler-specific behavior.

Toolchain adapters implement this interface; nothing else in NukeBuild may
know how a compiler is invoked. Responsibilities (specification §4.5):
discovery, version detection, environment configuration, compilation and
linking command generation, archiver selection, flag mapping and validation.

Three operations are deliberately separated:

- **Discovery** — locating an installation (``MsvcLocator``, PATH lookup).
- **Capability detection** — learning what the discovered compiler is and
  provides: ``version_string``, ``compiler_executable``,
  ``system_include_dirs``. Queried on demand; adapters cache results.
- **Validation** — ``validate()`` proving the toolchain can run builds.

``CompileCommand`` may reference *response files* for very long MSVC command
lines (Windows' 32 KiB process limit). The runner writes them before
executing; fingerprints and the compilation database use ``expanded_argv``,
so recorded commands stay accurate regardless of how they were delivered to
the process.
"""

from __future__ import annotations

import abc
import enum
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from nukebuild.model.toolchain import ToolchainId
from nukebuild.planner.settings import ArchiveSettings, CompileSettings, LinkSettings


class DependencyCaptureStyle(enum.Enum):
    """How header dependencies are reported by a toolchain."""

    NONE = "none"
    DEPFILE = "depfile"  # GCC/Clang: ``-MMD -MF <file>``
    SOURCE_DEPENDENCIES = "source-dependencies"  # MSVC: ``/sourceDependencies <file>``
    SHOW_INCLUDES = "show-includes"  # clang-cl: ``/showIncludes`` stdout parsing


@dataclass(frozen=True)
class ResponseFile:
    """Arguments delivered to a tool via an ``@file`` on its command line."""

    path: Path
    arguments: Tuple[str, ...]


@dataclass(frozen=True)
class CompileCommand:
    """A compilation command, possibly using response files."""

    argv: Tuple[str, ...]
    response_files: Tuple[ResponseFile, ...] = ()

    @property
    def expanded_argv(self) -> Tuple[str, ...]:
        """``argv`` with ``@file`` references replaced by their arguments."""
        if not self.response_files:
            return self.argv
        by_path = {str(item.path): item.arguments for item in self.response_files}
        expanded = []
        for part in self.argv:
            if part.startswith("@") and part[1:] in by_path:
                expanded.extend(by_path[part[1:]])
            else:
                expanded.append(part)
        return tuple(expanded)


@dataclass(frozen=True)
class DependencyCapture:
    """Where a compile step's header dependency information lands."""

    style: DependencyCaptureStyle
    path: Optional[Path] = None


class Toolchain(abc.ABC):
    """A C++ toolchain (compiler + archiver + linker + environment)."""

    @property
    @abc.abstractmethod
    def identifier(self) -> ToolchainId:
        """The stable identifier used by --toolchain and output paths."""

    @property
    @abc.abstractmethod
    def description(self) -> str:
        """Human-readable identification, e.g. ``MSVC 19.40 (VS 2022)``."""

    # -- file suffixes --------------------------------------------------------

    @property
    def object_suffix(self) -> str:
        return ".obj" if self.identifier in (ToolchainId.MSVC, ToolchainId.CLANG_CL) else ".o"

    @property
    def executable_suffix(self) -> str:
        return ".exe" if self.identifier in (ToolchainId.MSVC, ToolchainId.CLANG_CL) else ""

    @property
    def static_library_suffix(self) -> str:
        return ".lib" if self.identifier in (ToolchainId.MSVC, ToolchainId.CLANG_CL) else ".a"

    @property
    def shared_library_suffix(self) -> str:
        return ".dll" if self.identifier in (ToolchainId.MSVC, ToolchainId.CLANG_CL) else ".so"

    @property
    def import_library_suffix(self) -> str:
        """Import-library suffix for shared libraries ("" when not used)."""
        return ".lib" if self.identifier in (ToolchainId.MSVC, ToolchainId.CLANG_CL) else ""

    # -- capability detection ---------------------------------------------------
    # Discovery (finding an installation) and validation (is it usable) are
    # separate operations; these members report capabilities of an already
    # discovered toolchain, queried on demand and cached by the adapters.

    @property
    @abc.abstractmethod
    def version_string(self) -> str:
        """Compiler version, e.g. ``19.40.33811`` — participates in fingerprints."""

    @property
    def compiler_executable(self) -> Optional[Path]:
        """The compiler driver executable, if the toolchain has a single one.

        Reported for IDE integration (compiler path shown to IntelliSense)
        and diagnostics; not used to build commands.
        """
        return None

    def system_include_dirs(self) -> Tuple[Path, ...]:
        """Directories the compiler searches for system headers by default.

        Used by IDE integration and diagnostics — build commands already
        imply them and never need them appended.
        """
        return ()

    # -- command generation ---------------------------------------------------

    @abc.abstractmethod
    def compile_command(self, settings: CompileSettings, output: Path) -> CompileCommand:
        """Arguments that compile ``settings.source`` into ``output``."""

    @abc.abstractmethod
    def archive_command(self, settings: ArchiveSettings, output: Path) -> Tuple[str, ...]:
        """Arguments that archive objects into the static library ``output``."""

    @abc.abstractmethod
    def link_command(self, settings: LinkSettings, output: Path) -> Tuple[str, ...]:
        """Arguments that link objects (and libraries) into ``output``."""

    @abc.abstractmethod
    def dependency_capture(self, settings: CompileSettings, output: Path) -> DependencyCapture:
        """How header dependencies are captured for this compilation."""

    # -- environment ----------------------------------------------------------

    @abc.abstractmethod
    def environment(self) -> Dict[str, str]:
        """Environment variables merged into every child process."""

    # -- validation -----------------------------------------------------------

    @abc.abstractmethod
    def validate(self) -> None:
        """Raise :class:`ToolchainError` if the toolchain cannot run builds."""


__all__ = [
    "CompileCommand",
    "DependencyCapture",
    "DependencyCaptureStyle",
    "ResponseFile",
    "Toolchain",
]

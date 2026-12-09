"""Test doubles implementing the Toolchain interface.

``FakeToolchain`` produces simple, predictable commands so planner tests can
assert on command content without invoking any real compiler.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Tuple

from nukebuild.model.toolchain import ToolchainId
from nukebuild.planner.settings import ArchiveSettings, CompileSettings, LinkSettings
from nukebuild.toolchains.base import (
    CompileCommand,
    DependencyCapture,
    DependencyCaptureStyle,
    Toolchain,
)


class FakeToolchain(Toolchain):
    """A deterministic stand-in toolchain with GCC-style suffixes."""

    @property
    def identifier(self) -> ToolchainId:
        return ToolchainId.GCC

    @property
    def description(self) -> str:
        return "fake 1.0 (test)"

    @property
    def version_string(self) -> str:
        return "1.0"

    @property
    def compiler_executable(self):
        return Path("/usr/bin/fakecc")

    def compile_command(self, settings: CompileSettings, output: Path) -> CompileCommand:
        argv = ["fakecc", "-c", str(settings.source), "-o", str(output)]
        if settings.debug_info:
            argv.append("-g")
        if settings.optimization == "speed":
            argv.append("-O2")
        elif settings.optimization == "size":
            argv.append("-Os")
        elif settings.optimization == "none":
            argv.append("-O0")
        if settings.cpp_standard:
            argv.append(f"-std=c++{settings.cpp_standard}")
        for directory in settings.include_dirs:
            argv.extend(["-I", str(directory)])
        for define in settings.defines:
            argv.extend(["-D", define])
        argv.extend(settings.compile_options)
        return CompileCommand(argv=tuple(argv))

    def archive_command(self, settings: ArchiveSettings, output: Path) -> Tuple[str, ...]:
        return tuple(["fakelib", "rcs", str(output), *map(str, settings.objects)])

    def link_command(self, settings: LinkSettings, output: Path) -> Tuple[str, ...]:
        argv = ["fakeld", "-o", str(output)]
        argv.extend(str(obj) for obj in settings.objects)
        argv.extend(str(library) for library in settings.libraries)
        argv.extend(settings.link_options)
        return tuple(argv)

    def dependency_capture(self, settings: CompileSettings, output: Path) -> DependencyCapture:
        return DependencyCapture(
            style=DependencyCaptureStyle.DEPFILE,
            path=output.with_suffix(output.suffix + ".d"),
        )

    def environment(self) -> Dict[str, str]:
        return {"FAKE_TOOLCHAIN": "1"}

    def validate(self) -> None:
        return None

"""Toolchain abstraction and adapters: MSVC, GCC, Clang, Clang-cl."""

from nukebuild.toolchains.base import (
    CompileCommand,
    DependencyCapture,
    DependencyCaptureStyle,
    ResponseFile,
    Toolchain,
)
from nukebuild.toolchains.clang_cl import ClangClToolchain
from nukebuild.toolchains.msvc import MsvcInstallation, MsvcLocator, MsvcToolchain, WindowsSdk
from nukebuild.toolchains.posix import ClangToolchain, GccToolchain, PosixToolchain, parse_system_include_report
from nukebuild.toolchains.registry import ToolchainStatus, probe_toolchains, resolve_toolchain

__all__ = [
    "ClangClToolchain",
    "ClangToolchain",
    "CompileCommand",
    "DependencyCapture",
    "DependencyCaptureStyle",
    "GccToolchain",
    "MsvcInstallation",
    "MsvcLocator",
    "MsvcToolchain",
    "PosixToolchain",
    "ResponseFile",
    "Toolchain",
    "ToolchainStatus",
    "WindowsSdk",
    "parse_system_include_report",
    "probe_toolchains",
    "resolve_toolchain",
]

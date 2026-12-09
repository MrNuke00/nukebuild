"""Exception hierarchy for NukeBuild.

Distinguishing error classes is part of the diagnostics contract (see
docs/architecture.md): configuration errors, graph errors, toolchain errors
and build-step failures are reported differently and all carry enough context
for the CLI to print something actionable.
"""

from __future__ import annotations

from typing import Optional, Sequence


class NukeBuildError(Exception):
    """Base class for every error NukeBuild reports deliberately."""


class ConfigurationError(NukeBuildError):
    """The developer's project configuration is invalid or failed to load."""

    def __init__(self, message: str, *, file: Optional[str] = None, line: Optional[int] = None, hint: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.file = file
        self.line = line
        self.hint = hint

    def __str__(self) -> str:
        location = ""
        if self.file is not None:
            location = self.file
            if self.line is not None:
                location += f":{self.line}"
        text = f"configuration error: {self.message}"
        if location:
            text = f"{text} [{location}]"
        if self.hint:
            text += f"\n  hint: {self.hint}"
        return text


class GraphError(NukeBuildError):
    """The target dependency graph is invalid (missing target, cycle)."""


class ToolchainError(NukeBuildError):
    """A toolchain could not be found, validated, or failed to run."""

    def __init__(self, message: str, *, tool: Optional[str] = None, hint: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.tool = tool
        self.hint = hint

    def __str__(self) -> str:
        if self.tool:
            text = f"toolchain error: {self.message} [tool: {self.tool}]"
        else:
            text = f"toolchain error: {self.message}"
        if self.hint:
            text += f"\n  hint: {self.hint}"
        return text


class BuildStepError(NukeBuildError):
    """A compiler, archiver or linker step failed.

    The original tool output is preserved verbatim on ``output`` so the CLI
    can show it unchanged.
    """

    def __init__(self, step: str, argv: Sequence[str], exit_code: int, output: str) -> None:
        super().__init__(f"{step} failed with exit code {exit_code}")
        self.step = step
        self.argv = list(argv)
        self.exit_code = exit_code
        self.output = output

    def command_line(self) -> str:
        from shlex import quote

        return " ".join(quote(part) for part in self.argv)

    def __str__(self) -> str:
        return (
            f"{self.step} failed with exit code {self.exit_code}\n"
            f"  command: {self.command_line()}"
        )


class CompileError(BuildStepError):
    """A compilation step failed."""


class ArchiveError(BuildStepError):
    """An archiver (static library) step failed."""


class LinkError(BuildStepError):
    """A linker step failed."""


class InternalError(NukeBuildError):
    """An invariant was violated inside NukeBuild itself (a bug)."""


__all__ = [
    "NukeBuildError",
    "ConfigurationError",
    "GraphError",
    "ToolchainError",
    "BuildStepError",
    "CompileError",
    "ArchiveError",
    "LinkError",
    "InternalError",
]

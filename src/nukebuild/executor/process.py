"""Process execution — the only place NukeBuild spawns tools.

Processes are invoked with argument lists and output is captured. Native
executables run directly; Windows batch launchers are dispatched through
``cmd.exe``. Missing tools become a clear :class:`ToolchainError`.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Mapping, Optional, Sequence, Tuple

from nukebuild.diagnostics.errors import InternalError, ToolchainError


@dataclass(frozen=True)
class ProcessResult:
    """The outcome of one tool invocation."""

    argv: Tuple[str, ...]
    exit_code: int
    stdout: str
    stderr: str

    @property
    def output(self) -> str:
        """Combined output, stdout first — used for diagnostics."""
        if self.stdout and self.stderr:
            return self.stdout.rstrip("\n") + "\n" + self.stderr
        return self.stdout or self.stderr


def subprocess_run(argv: Sequence[str], **kwargs):
    """Run a process, correctly dispatching Windows batch launchers.

    ``CreateProcess`` cannot execute ``.cmd``/``.bat`` files directly. Tool
    discovery may legitimately return such launchers (and tests use them to
    provide portable compiler doubles), so route only those commands through
    ``cmd.exe``. Native executables continue to run without a shell.
    """
    if not argv:
        raise InternalError("subprocess_run called with an empty argv")
    executable = str(argv[0])
    if os.name == "nt" and Path(executable).suffix.lower() in {".cmd", ".bat"}:
        comspec = os.environ.get("COMSPEC") or str(
            Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe"
        )
        # Include cmd.exe as argv[0] in the raw command line: when
        # ``executable=`` is supplied, subprocess does not add it for us.
        command_line = f'"{comspec}" /d /c call "{executable}"'
        if len(argv) > 1:
            command_line += " " + subprocess.list2cmdline(list(argv[1:]))
        return subprocess.run(command_line, executable=comspec, **kwargs)
    return subprocess.run(list(argv), **kwargs)


def run_process(
    argv: Sequence[str],
    *,
    env: Optional[Mapping[str, str]] = None,
    cwd: Optional[Path] = None,
    timeout: Optional[float] = None,
    input: Optional[str] = None,
) -> ProcessResult:
    """Run ``argv`` as a process and capture its output.

    ``env`` is used verbatim when given; pass a merged environment (see
    :func:`merged_environment`). ``input`` feeds the process stdin (used for
    compiler capability queries). No shell is involved at any point.
    """
    if not argv:
        raise InternalError("run_process called with an empty argv")
    try:
        completed = subprocess_run(
            list(argv),
            env=dict(env) if env is not None else None,
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            input=input,
        )
    except FileNotFoundError as error:
        raise ToolchainError(
            f"tool not found: {argv[0]}", tool=argv[0]
        ) from error
    except PermissionError as error:
        raise ToolchainError(
            f"tool is not executable: {argv[0]}", tool=argv[0]
        ) from error
    except subprocess.TimeoutExpired as error:
        raise ToolchainError(
            f"tool timed out after {error.timeout}s: {argv[0]}", tool=argv[0]
        ) from error
    return ProcessResult(
        argv=tuple(argv),
        exit_code=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
    )


def merged_environment(overrides: Mapping[str, str]) -> Dict[str, str]:
    """The current environment plus a toolchain's overrides."""
    environment = dict(os.environ)
    environment.update(overrides)
    return environment


__all__ = ["ProcessResult", "merged_environment", "run_process", "subprocess_run"]

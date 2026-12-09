"""Process execution — the only place NukeBuild spawns tools.

Processes are always invoked with argument *lists* (never a shell string),
output is captured, and a missing executable becomes a clear
:class:`ToolchainError` instead of a traceback.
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
        completed = subprocess.run(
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


__all__ = ["ProcessResult", "merged_environment", "run_process"]

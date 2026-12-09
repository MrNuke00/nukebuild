"""Console reporting.

All CLI-visible output flows through :class:`Console` so that verbosity
(--quiet / --verbose), color handling (TTY detection, --no-color, NO_COLOR)
and stream routing (stdout vs stderr) are decided in exactly one place.
Compiler output is passed through unchanged via :meth:`Console.plain` so the
original diagnostics remain intact for humans and for IDE problem matchers.
"""

from __future__ import annotations

import os
import sys
import threading
from typing import Optional, TextIO

_PREFIX = "[nukebuild]"

_COLOR_CODES = {
    "red": "\x1b[31m",
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "cyan": "\x1b[36m",
    "dim": "\x1b[2m",
}
_RESET = "\x1b[0m"


class Console:
    """Formats NukeBuild's terminal output.

    A lock guards writes so the parallel build runner's worker threads never
    interleave partial lines.
    """

    def __init__(
        self,
        *,
        no_color: bool = False,
        quiet: bool = False,
        verbose: bool = False,
        stdout: Optional[TextIO] = None,
        stderr: Optional[TextIO] = None,
    ) -> None:
        self._stdout = stdout if stdout is not None else sys.stdout
        self._stderr = stderr if stderr is not None else sys.stderr
        self.quiet = quiet
        self.verbose = verbose
        self._color = self._detect_color(no_color)
        self._lock = threading.Lock()

    def _detect_color(self, no_color: bool) -> bool:
        if no_color or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
            return False
        return hasattr(self._stdout, "isatty") and self._stdout.isatty()

    # -- writing -----------------------------------------------------------

    def _write(self, text: str, *, stream: TextIO, color: Optional[str] = None) -> None:
        if color and self._color:
            text = f"{_COLOR_CODES[color]}{text}{_RESET}"
        with self._lock:
            stream.write(text + "\n")
            stream.flush()

    # -- message levels ----------------------------------------------------

    def info(self, message: str) -> None:
        """Progress information (suppressed by --quiet)."""
        if self.quiet:
            return
        self._write(f"{_PREFIX} {message}", stream=self._stdout, color="cyan")

    def success(self, message: str) -> None:
        if self.quiet:
            return
        self._write(f"{_PREFIX} OK {message}", stream=self._stdout, color="green")

    def warn(self, message: str) -> None:
        if self.quiet:
            return
        self._write(f"{_PREFIX} warning: {message}", stream=self._stdout, color="yellow")

    def error(self, message: str) -> None:
        self._write(f"{_PREFIX} error: {message}", stream=self._stderr, color="red")

    def detail(self, message: str) -> None:
        """Extra information, shown only with --verbose."""
        if not self.verbose:
            return
        self._write(f"{_PREFIX}   {message}", stream=self._stdout, color="dim")

    def plain(self, text: str) -> None:
        """Pass-through output (compiler output, program output)."""
        if self.quiet:
            return
        self._write(text, stream=self._stdout)


__all__ = ["Console"]

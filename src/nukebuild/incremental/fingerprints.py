"""Fingerprints and dependency-file parsers.

An action's fingerprint covers everything that must trigger a rebuild
(specification §4.8): the exact command (flags, defines, include paths,
standard), the toolchain identity and version, the output path, and the
*content hashes* of its input files. Header dependencies are recorded per
compilation from compiler-generated dependency information — never from
guesswork — and re-verified by content hash on every check.

Content hashes (not timestamps) are used deliberately: clocks lie across
checkouts, archives and network filesystems, and a silently outdated binary
is the worst failure mode a build system can have.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from nukebuild.diagnostics.errors import InternalError
from nukebuild.executor.process import ProcessResult
from nukebuild.planner.plan import BuildAction
from nukebuild.toolchains.base import DependencyCaptureStyle, Toolchain
from nukebuild.utilities.jsonio import canonical_json

_SHOW_INCLUDES = re.compile(r"(?:Note: including file:|Примечание: включение файла:)\s*(.+)")


def file_hash(path: Path) -> str:
    """SHA-256 of a file's content."""
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def action_fingerprint(action: BuildAction, toolchain: Toolchain) -> str:
    """Stable identity of one build action (see module docstring)."""
    input_hashes = {}
    for path in action.inputs:
        try:
            input_hashes[str(path)] = file_hash(path)
        except OSError:
            # A missing input is a failure the executor will report clearly;
            # fingerprinting must not crash first.
            input_hashes[str(path)] = "missing"
    payload = {
        "kind": action.kind.value,
        "target": action.target,
        "command": [str(part) for part in action.expanded_command],
        "toolchain": {
            "id": toolchain.identifier.value,
            "version": toolchain.version_string,
        },
        "output": str(action.output),
        "inputs": input_hashes,
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def dependency_hashes(paths: Iterable[Path]) -> Dict[str, str]:
    """Content hashes for dependency files that currently exist."""
    hashes: Dict[str, str] = {}
    for path in paths:
        try:
            hashes[str(path)] = file_hash(path)
        except OSError:
            continue  # deleted headers are reported by the compiler next build
    return hashes


# -- dependency information parsing -------------------------------------------


def parse_depfile(text: str, *, cwd: Optional[Path] = None) -> List[Path]:
    """Parse a GCC/Clang ``.d`` depfile into absolute dependency paths.

    Handles LF/CRLF line continuations, escaped spaces, and native Windows
    path separators (including make-escaped backslash pairs).
    The ``target.o:`` prefix is skipped by locating the first ``": "``
    separator — safe on Windows, where absolute paths contain a drive colon.
    """
    # Make depfiles may use CRLF on Windows. Consume the backslash that
    # continues a logical line regardless of the newline convention.
    joined = re.sub(r"\\\r?\n", " ", text)
    separator = joined.find(": ")
    body = joined[separator + 2 :] if separator >= 0 else joined
    return _tokenize_depfile(body, cwd=cwd)


def _tokenize_depfile(body: str, *, cwd: Optional[Path]) -> List[Path]:
    tokens: List[str] = []
    current: List[str] = []
    index = 0
    while index < len(body):
        character = body[index]
        if character == "\\" and index + 1 < len(body):
            following = body[index + 1]
            # GNU make escapes whitespace (and a few make-special chars),
            # but Windows paths also use backslashes as directory separators.
            # Preserve ordinary backslashes instead of turning C:\Users into
            # C:Users; only consume a backslash when it actually escapes a
            # token delimiter or a make-special character.
            if following == "\\":
                # A doubled backslash is make's escaped literal backslash.
                # Preserve a leading pair for UNC paths; collapse pairs in
                # ordinary drive paths to one directory separator.
                if not current:
                    current.extend(("\\", "\\"))
                else:
                    current.append("\\")
                index += 2
                continue
            if following.isspace() or following in "#$":
                current.append(following)
                index += 2
                continue
            # A single backslash before an ordinary character is a native
            # Windows path separator, not a make escape.
            current.append("\\")
            index += 1
            continue
        if character.isspace():
            if current:
                tokens.append("".join(current))
                current = []
        else:
            current.append(character)
        index += 1
    if current:
        tokens.append("".join(current))
    return [_normalize_dependency(token, cwd=cwd) for token in tokens if token]


def parse_source_dependencies(path: Path, *, cwd: Optional[Path] = None) -> List[Path]:
    """Parse an MSVC ``/sourceDependencies`` JSON file (VS 2019+).

    The real format nests everything under a top-level ``"Data"`` object —
    ``{"Version": "...", "Data": {"Source": ..., "Includes": [...], ...}}`` —
    confirmed against genuine ``cl.exe`` output during real-Windows
    validation. An earlier version of this parser read a top-level
    ``"Includes"`` key that does not exist in real output; ``dict.get``'s
    default silently turned that into "no dependencies" with no error
    anywhere, which is exactly why a missing or differently-shaped ``"Data"``
    section is now a loud, explicit failure instead of another silent one.
    """
    with open(path, "r", encoding="utf-8") as stream:
        data = json.load(stream)
    section = data.get("Data")
    if not isinstance(section, dict):
        raise InternalError(f"unexpected /sourceDependencies format in {path}")
    includes = section.get("Includes", [])
    if not isinstance(includes, list):
        raise InternalError(f"unexpected /sourceDependencies format in {path}")
    return [
        _normalize_dependency(str(item), cwd=cwd) for item in includes if str(item)
    ]


def parse_show_includes(output: ProcessResult, *, cwd: Optional[Path] = None) -> List[Path]:
    """Parse ``/showIncludes`` stdout (clang-cl: stable English prefix).

    cl.exe localizes this prefix, which is why MSVC itself uses
    ``/sourceDependencies`` instead; this parser exists for clang-cl, whose
    output is not localized.
    """
    paths: List[Path] = []
    for line in (output.stdout + output.stderr).splitlines():
        match = _SHOW_INCLUDES.search(line)
        if match:
            paths.append(_normalize_dependency(match.group(1).strip(), cwd=cwd))
    return paths


def read_dependencies(
    action: BuildAction,
    result: ProcessResult,
    *,
    cwd: Optional[Path] = None,
) -> List[Path]:
    """Extract the dependency list for a finished compile action."""
    capture = action.dependency_capture
    if capture is None:
        return []
    if capture.style is DependencyCaptureStyle.DEPFILE and capture.path is not None:
        if not capture.path.is_file():
            return []
        return parse_depfile(capture.path.read_text(encoding="utf-8", errors="replace"), cwd=cwd)
    if (
        capture.style is DependencyCaptureStyle.SOURCE_DEPENDENCIES
        and capture.path is not None
        and capture.path.is_file()
    ):
        return parse_source_dependencies(capture.path, cwd=cwd)
    if capture.style is DependencyCaptureStyle.SHOW_INCLUDES:
        return parse_show_includes(result, cwd=cwd)
    return []


def _normalize_dependency(raw: str, *, cwd: Optional[Path]) -> Path:
    path = Path(raw)

    if _is_windows_style_absolute(raw):
        # pathlib.Path follows the host OS. Do not turn a Windows path into
        # a fake POSIX absolute path when reading a foreign-platform depfile.
        if os.name != "nt":
            return path
        try:
            return path.resolve()
        except OSError:
            return path

    if path.is_absolute():
        try:
            return path.resolve()
        except OSError:
            return path

    base = cwd if cwd is not None else Path.cwd()
    return (base / path).resolve()


def _is_windows_style_absolute(raw: str) -> bool:
    """Drive-letter (``C:\\x``) or UNC (``\\\\srv\\x``) paths."""
    return bool(re.match(r"^[A-Za-z]:[/\\]", raw)) or raw.startswith("\\\\")


__all__ = [
    "action_fingerprint",
    "dependency_hashes",
    "file_hash",
    "parse_depfile",
    "parse_show_includes",
    "parse_source_dependencies",
    "read_dependencies",
]

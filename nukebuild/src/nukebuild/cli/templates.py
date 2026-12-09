"""Extensible project-template registry used by ``nukebuild init``.

Third-party packages may expose templates through the ``nukebuild.templates``
entry-point group. A loaded entry point must return a ProjectTemplate or a
sequence of ProjectTemplate objects. Custom generators return a mapping of
relative file paths to UTF-8 text; one entry must be ``build.py``.
"""
from __future__ import annotations

from dataclasses import dataclass
from importlib import metadata
from pathlib import PurePosixPath, PureWindowsPath
from typing import Callable, Mapping, Optional, Tuple


@dataclass(frozen=True)
class ProjectTemplate:
    identifier: str
    label: str
    generator: Callable[[str, Optional[str]], Mapping[str, str]]


_TEMPLATES: dict[str, ProjectTemplate] = {}
_BUILTIN_IDS = {"empty", "executable", "static-library", "shared-library"}


def register_template(template: ProjectTemplate) -> None:
    """Register a third-party template without modifying NukeBuild core."""
    identifier = str(template.identifier).strip()
    if not identifier or identifier in _TEMPLATES or identifier in _BUILTIN_IDS:
        raise ValueError(f"project template '{identifier}' is empty or already registered")
    if not callable(template.generator):
        raise TypeError("project template generator must be callable")
    _TEMPLATES[identifier] = template


def load_template_plugins() -> None:
    """Load optional template providers declared by installed packages."""
    try:
        entries = metadata.entry_points(group="nukebuild.templates")
    except TypeError:  # Python versions with the older entry_points API.
        entries = metadata.entry_points().get("nukebuild.templates", ())
    for entry in entries:
        loaded = entry.load()
        provided = loaded() if callable(loaded) and not isinstance(loaded, ProjectTemplate) else loaded
        values = provided if isinstance(provided, (tuple, list)) else (provided,)
        for template in values:
            if not isinstance(template, ProjectTemplate):
                raise TypeError(
                    f"template entry point '{entry.name}' must provide ProjectTemplate objects"
                )
            register_template(template)


def custom_template(identifier: str) -> Optional[ProjectTemplate]:
    load_template_plugins()
    return _TEMPLATES.get(identifier)


def custom_templates() -> Tuple[ProjectTemplate, ...]:
    load_template_plugins()
    return tuple(_TEMPLATES.values())


def validate_template_files(files: Mapping[str, str]) -> dict[str, str]:
    """Validate plugin output paths and content before writing any files."""
    if "build.py" not in files:
        raise ValueError("custom project templates must provide 'build.py'")
    validated: dict[str, str] = {}
    for raw_path, content in files.items():
        raw = str(raw_path)
        path = PurePosixPath(raw)
        windows_path = PureWindowsPath(raw)
        if path.is_absolute() or windows_path.is_absolute() or windows_path.drive or ".." in path.parts or ".." in windows_path.parts or not path.parts:
            raise ValueError(f"unsafe template output path: {raw_path!r}")
        if not isinstance(content, str):
            raise TypeError(f"template output for {raw_path!r} must be text")
        validated[path.as_posix()] = content
    return validated

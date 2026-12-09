"""Configuration loading: discovery and execution of ``build.py`` files.

The configuration file is *trusted Python code*: NukeBuild executes it and
documents that fact — no sandboxing is claimed or attempted. Loading is
deliberately separated from building: a configuration can be loaded,
validated and inspected without ever invoking a compiler.

The file is executed with its own namespace and ``__file__`` set. Its
directory is intentionally **not** added to ``sys.path``: a project file
happens to be named ``build.py``, and must never shadow the installed
package. After execution the loader scans the namespace for the single
:class:`~nukebuild.api.Project` instance; zero or several instances is an
error, so the loader never depends on a specific variable name.
"""

from __future__ import annotations

import builtins
import traceback
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from nukebuild.api import Project
from nukebuild.cache.context import CacheSession, activate_cache_session, reset_cache_session
from nukebuild.configuration.validation import ensure_valid
from nukebuild.diagnostics.errors import ConfigurationError, NukeBuildError
from nukebuild.model.project import ProjectModel

CONFIG_FILENAME = "build.py"


def discover_config(start: Path) -> Path:
    """Find the nearest ``build.py`` at or above ``start``."""
    directory = start.resolve()
    while True:
        candidate = directory / CONFIG_FILENAME
        if candidate.is_file():
            return candidate
        parent = directory.parent
        if parent == directory:
            break
        directory = parent
    raise ConfigurationError(
        f"no {CONFIG_FILENAME} found (searched upwards from {start.resolve()})",
        hint="create a build.py, or pass --config PATH",
    )


def load_config(
    path: Optional[Path] = None,
    *,
    start: Optional[Path] = None,
    cache_definitions: Sequence[str] = (),
) -> ProjectModel:
    """Load a project configuration and return the validated model.

    Pass an explicit ``path`` or a discovery ``start`` directory (defaults to
    the current working directory when neither is given).
    """
    if path is None:
        path = discover_config(start if start is not None else Path.cwd())
    path = Path(path).resolve()
    if not path.is_file():
        raise ConfigurationError(f"configuration file not found: {path}")

    try:
        source = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigurationError(f"cannot read configuration file {path}: {error}") from error

    try:
        code = compile(source, str(path), "exec")
    except SyntaxError as error:
        raise ConfigurationError(
            f"syntax error: {error.msg}", file=str(path), line=error.lineno
        ) from error

    namespace: Dict[str, Any] = {
        "__name__": "__nukebuild_config__",
        "__file__": str(path),
        "__builtins__": builtins,
    }
    cache_session = CacheSession(path.parent, cache_definitions)
    cache_token = activate_cache_session(cache_session)
    try:
        exec(code, namespace)  # noqa: S102 - by design: trusted developer code
    except NukeBuildError:
        # A deliberate NukeBuildError from the configuration (e.g. an invalid
        # declaration) is already a good error; surface it unchanged.
        raise
    except Exception as error:
        file, line = _config_location(error, path)
        raise ConfigurationError(
            f"error while executing configuration: {error}", file=file, line=line
        ) from error
    finally:
        reset_cache_session(cache_token)

    projects = [value for value in namespace.values() if isinstance(value, Project)]
    if not projects:
        raise ConfigurationError(
            f"no Project defined in {path.name}",
            hint='create exactly one, e.g. project = Project("MyProject")',
        )
    if len(projects) > 1:
        names = ", ".join(repr(project.name) for project in projects)
        raise ConfigurationError(
            f"multiple Project instances defined ({names}); define exactly one"
        )

    # Persist command-line -D definitions even when the project file does not
    # reference every supplied variable yet. The cache remains project-local.
    session_token = activate_cache_session(cache_session)
    try:
        cache_session.store(projects[0]._build_dir)
    finally:
        reset_cache_session(session_token)

    model = projects[0]._build_model(root=path.parent)
    ensure_valid(model)
    return model


def _config_location(error: BaseException, path: Path) -> Tuple[Optional[str], Optional[int]]:
    """Best-effort file/line of the innermost frame inside the config file."""
    target = str(path)
    for frame in reversed(traceback.extract_tb(error.__traceback__)):
        if frame.filename == target:
            return frame.filename, frame.lineno
    return target, None


__all__ = ["CONFIG_FILENAME", "discover_config", "load_config"]

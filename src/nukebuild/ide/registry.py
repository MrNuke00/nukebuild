"""Registry of development environments.

Environments register here once — :mod:`nukebuild.ide` registers the
built-ins (Zed, VS Code, Visual Studio) at import time. The CLI resolves
``ide generate`` names and lists the accepted choices through this registry
only, so adding a new environment means implementing the base class and
registering it; no NukeBuild core component changes.
"""

from __future__ import annotations

from typing import Dict, Tuple

from nukebuild.diagnostics.errors import NukeBuildError
from nukebuild.ide.base import DevelopmentEnvironment

_ENVIRONMENTS: Dict[str, DevelopmentEnvironment] = {}


def register_environment(environment: DevelopmentEnvironment) -> None:
    """Register a development environment implementation.

    Called once per environment; a duplicate identifier is a programming
    error and raises immediately rather than silently shadowing.
    """
    identifier = environment.identifier
    if identifier in _ENVIRONMENTS:
        raise ValueError(f"development environment '{identifier}' is already registered")
    _ENVIRONMENTS[identifier] = environment


def find_environment(identifier: str) -> DevelopmentEnvironment:
    """Look up an environment by identifier; unknown names raise a clear error."""
    try:
        return _ENVIRONMENTS[identifier]
    except KeyError:
        available = ", ".join(_ENVIRONMENTS) or "none"
        raise NukeBuildError(
            f"unknown development environment '{identifier}' (available: {available})"
        ) from None


def environment_identifiers() -> Tuple[str, ...]:
    """Every registered identifier, in registration order (stable for the CLI)."""
    return tuple(_ENVIRONMENTS)


def registered_environments() -> Tuple[DevelopmentEnvironment, ...]:
    """Return registered integrations in deterministic registration order."""
    return tuple(_ENVIRONMENTS.values())


__all__ = [
    "environment_identifiers",
    "find_environment",
    "register_environment",
    "registered_environments",
]

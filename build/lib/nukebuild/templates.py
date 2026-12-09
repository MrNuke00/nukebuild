"""Public API for registering NukeBuild project templates.

Third-party packages can register templates directly or expose a provider
through the ``nukebuild.templates`` Python entry-point group.
"""
from nukebuild.cli.templates import ProjectTemplate, register_template

__all__ = ["ProjectTemplate", "register_template"]

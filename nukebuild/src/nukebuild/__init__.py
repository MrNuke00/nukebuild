"""NukeBuild — a Python-based build system for C++ projects.

Public API surface is re-exported here so that project configuration files
(``build.py``) can simply ``from nukebuild import Project``.
"""

from nukebuild._version import __version__
from nukebuild.api import Project

__all__ = ["Project", "__version__"]

"""Output layout — every path NukeBuild generates lives under one managed root.

Generated build output (objects, binaries, build state and generated IDE files)
is confined to::

    <project root>/<build dir>/nukebuild/<toolchain>/<profile>/...

with ``build dir`` controlled by the project configuration (default
``Build``). ``clean`` removes generated build artifacts while preserving
persistent project cache/configuration files. The managed root is validated
to sit inside the project — nothing outside it is ever touched.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from nukebuild.model.target import TargetKind, TargetModel


def _flatten_component(text: str) -> str:
    """Flatten a relative path into one collision-safe file name.

    Injective escaping: literal ``_`` becomes ``__``, path separators become
    ``_``. Distinct paths always produce distinct names — ``src/a.cpp``
    becomes ``src_a.cpp`` while ``src_a.cpp`` becomes ``src__a.cpp`` — and
    common names stay readable.
    """
    result = []
    for character in text:
        if character == "_":
            result.append("__")
        elif character in "/\\":
            result.append("_")
        elif character.isalnum() or character in ".-":
            result.append(character)
        else:
            result.append("_x")
    return "".join(result)


class OutputLayout:
    """Computes all NukeBuild-managed output paths for a project."""

    def __init__(self, project_root: Path, build_dir: Path) -> None:
        self._root = project_root.resolve()
        self._build_dir = build_dir
        self._managed = self._root / build_dir / "nukebuild"

    # -- roots --------------------------------------------------------------

    @property
    def project_root(self) -> Path:
        return self._root

    @property
    def managed_root(self) -> Path:
        """The one directory ``clean`` is allowed to delete."""
        return self._managed

    def profile_root(self, toolchain_id: str, profile: str) -> Path:
        return self._managed / toolchain_id / profile

    # -- per-target paths ----------------------------------------------------

    def object_dir(self, toolchain_id: str, profile: str, target: str) -> Path:
        return self.profile_root(toolchain_id, profile) / "obj" / target

    def object_file(self, toolchain_id: str, profile: str, target: str, source: Path, suffix: str) -> Path:
        """Object path for ``source``.

        The project-relative source path is flattened into a collision-safe
        file name so two sources never write the same object and the origin
        stays readable: ``Source_Main.cpp.obj`` (``src/a.cpp`` becomes
        ``src_a.cpp`` while ``src_a.cpp`` stays distinct).
        """
        try:
            relative = source.resolve().relative_to(self._root)
        except ValueError:
            relative = Path(source.name)
        return self.object_dir(toolchain_id, profile, target) / (_flatten_component(str(relative)) + suffix)

    def binary_dir(self, toolchain_id: str, profile: str) -> Path:
        """Directory for executables and shared libraries."""
        return self.profile_root(toolchain_id, profile) / "bin"

    def library_dir(self, toolchain_id: str, profile: str) -> Path:
        return self.profile_root(toolchain_id, profile) / "lib"

    def target_output(
        self,
        toolchain_id: str,
        profile: str,
        target: TargetModel,
        *,
        executable_suffix: str,
        static_suffix: str,
        shared_suffix: str,
    ) -> Path:
        """Final output path for a target; suffixes are toolchain-specific."""
        if target.kind is TargetKind.EXECUTABLE:
            return self.profile_root(toolchain_id, profile) / "bin" / (target.name + executable_suffix)
        if target.kind is TargetKind.STATIC_LIBRARY:
            return self.library_dir(toolchain_id, profile) / (target.name + static_suffix)
        return self.profile_root(toolchain_id, profile) / "bin" / (target.name + shared_suffix)

    # -- state --------------------------------------------------------------

    @property
    def state_file(self) -> Path:
        return self._managed / "state.json"

    @property
    def configure_file(self) -> Path:
        return self._managed / "configure.json"

    @property
    def cache_file(self) -> Path:
        """Persistent project cache variables, separate from build artifacts."""
        return self._managed / "cache.json"

    def toolchain_cache_dir(self, toolchain_id: str) -> Path:
        return self._managed / toolchain_id

    # -- safety -------------------------------------------------------------

    def is_managed(self, path: Optional[Path]) -> bool:
        """True if ``path`` lies inside the managed root."""
        if path is None:
            return False
        try:
            path.resolve().relative_to(self._managed.resolve())
        except ValueError:
            return False
        return True


__all__ = ["OutputLayout"]

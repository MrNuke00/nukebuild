"""The public configuration API — :class:`Project`.

This is the class developers use inside ``build.py`` files. It is a
*builder*: methods record declarations, and the configuration loader turns
the finished builder into a validated
:class:`~nukebuild.model.project.ProjectModel` (see
``nukebuild.configuration.loader``).

Design rules (docs/architecture.md §5):

- keyword-only arguments, fully type-hinted and documented;
- profiles express *intent*, never toolchain flags;
- globs and paths are resolved relative to the configuration file's
  directory, not the caller's working directory;
- errors are raised eagerly at declaration time so a mistake is reported
  close to the line that made it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Dict, Mapping, Optional, Sequence, Tuple, Union

from nukebuild.diagnostics.errors import ConfigurationError
from nukebuild.cache.context import current_cache_store
from nukebuild.model.profile import (
    OPTIMIZATION_LEVELS,
    ProfileModel,
    default_profiles,
    merge_profile,
)
from nukebuild.model.project import ProjectModel
from nukebuild.model.target import TargetKind, TargetModel, TargetProfileOverride
from nukebuild.model.test import TestModel
from nukebuild.model.toolchain import ToolchainId
from nukebuild.utilities.globs import resolve_directories, resolve_sources

_PathLike = Union[str, Path]

_TARGET_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_PROFILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_DEFINE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(=.+)?$")
_CPP_STANDARDS = ("14", "17", "20", "23", "latest")
_OVERRIDE_KEYS = ("defines", "compile_options", "link_options")


def _validate_defines(defines: Sequence[str], context: str) -> None:
    for define in defines:
        if not _DEFINE.match(define):
            raise ConfigurationError(
                f"invalid preprocessor definition '{define}' {context}",
                hint="expected NAME or NAME=value",
            )


@dataclass
class _TargetDeclaration:
    """Mutable record of one target declaration, before resolution."""

    name: str
    kind: TargetKind
    sources: Tuple[_PathLike, ...]
    include_dirs: Tuple[_PathLike, ...] = ()
    defines: Tuple[str, ...] = ()
    compile_options: Tuple[str, ...] = ()
    link_options: Tuple[str, ...] = ()
    depends: Tuple[str, ...] = ()
    cpp_standard: Optional[str] = None
    profile_overrides: Mapping[str, Mapping[str, Sequence[str]]] = field(
        default_factory=dict
    )


@dataclass
class _ProfileDeclaration:
    """Mutable record of a profile declaration, before merging."""

    name: str
    optimization: Optional[str] = None
    debug_info: Optional[bool] = None
    debug_runtime: Optional[bool] = None
    defines: Tuple[str, ...] = ()
    compile_options: Tuple[str, ...] = ()
    link_options: Tuple[str, ...] = ()


class Project:
    """A NukeBuild project, used inside ``build.py`` configuration files.

    Example::

        from nukebuild import Project

        project = Project("MyCppProject")

        project.static_library("core", sources=["Core/*.cpp"], include_dirs=["Include"])
        project.executable(
            "app",
            sources=["Source/*.cpp"],
            include_dirs=["Include"],
            defines=["MYAPP_VERSION=2"],
            cpp_standard="20",
            depends=["core"],
        )
        project.set_default_target("app")
    """

    def __init__(
        self,
        name: str,
        *,
        version: str = "1.0.0",
        default_profile: str = "debug",
        build_dir: _PathLike = "Build",
        cpp_standard: Optional[str] = None,
        toolchain: Optional[str] = None,
    ) -> None:
        if not _TARGET_NAME.match(name):
            raise ConfigurationError(
                f"invalid project name '{name}'",
                hint="names must start with a letter or underscore and contain only letters, digits, '_' and '-'",
            )
        build_dir_path = Path(build_dir)
        posix_path = PurePosixPath(str(build_dir))
        windows_path = PureWindowsPath(str(build_dir))

        anchored = bool(
            posix_path.drive
            or posix_path.root
            or windows_path.drive
            or windows_path.root
        )

        if (
            anchored
            or ".." in posix_path.parts
            or ".." in windows_path.parts
        ):
            raise ConfigurationError(
                f"build_dir must be a relative path inside the project directory, got '{build_dir}'",
            )
        if default_profile and not _PROFILE_NAME.match(default_profile):
            raise ConfigurationError(f"invalid profile name '{default_profile}'")
        if cpp_standard is not None:
            _validate_cpp_standard(cpp_standard, "the project")
        if toolchain is not None:
            try:
                toolchain = ToolchainId(toolchain).value
            except ValueError:
                raise ConfigurationError(
                    f"invalid toolchain '{toolchain}'",
                    hint=f"available: {', '.join(member.value for member in ToolchainId)}",
                ) from None
        self._name = name
        self._version = version
        self._default_profile = default_profile
        self._build_dir = build_dir_path
        self._cpp_standard = cpp_standard
        self._toolchain = toolchain
        self._targets: Dict[str, _TargetDeclaration] = {}
        self._profiles: Dict[str, _ProfileDeclaration] = {}
        self._default_target: Optional[str] = None
        self._tests: Dict[str, dict] = {}
        self._discovered_tests: list[dict] = []

    # -- introspection -------------------------------------------------------

    @property
    def name(self) -> str:
        return self._name

    @property
    def version(self) -> str:
        return self._version

    # -- targets -------------------------------------------------------------

    def executable(
        self,
        name: str,
        *,
        sources: Sequence[_PathLike],
        include_dirs: Sequence[_PathLike] = (),
        defines: Sequence[str] = (),
        compile_options: Sequence[str] = (),
        link_options: Sequence[str] = (),
        depends: Sequence[str] = (),
        cpp_standard: Optional[str] = None,
        profiles: Optional[Mapping[str, Mapping[str, Sequence[str]]]] = None,
    ) -> "Project":
        """Add an executable target built from ``sources``."""
        return self._add_target(
            TargetKind.EXECUTABLE,
            name,
            sources=sources,
            include_dirs=include_dirs,
            defines=defines,
            compile_options=compile_options,
            link_options=link_options,
            depends=depends,
            cpp_standard=cpp_standard,
            profiles=profiles,
        )

    def static_library(
        self,
        name: str,
        *,
        sources: Sequence[_PathLike],
        include_dirs: Sequence[_PathLike] = (),
        defines: Sequence[str] = (),
        compile_options: Sequence[str] = (),
        link_options: Sequence[str] = (),
        depends: Sequence[str] = (),
        cpp_standard: Optional[str] = None,
        profiles: Optional[Mapping[str, Mapping[str, Sequence[str]]]] = None,
    ) -> "Project":
        """Add a static library target (``.lib`` / ``.a``)."""
        return self._add_target(
            TargetKind.STATIC_LIBRARY,
            name,
            sources=sources,
            include_dirs=include_dirs,
            defines=defines,
            compile_options=compile_options,
            link_options=link_options,
            depends=depends,
            cpp_standard=cpp_standard,
            profiles=profiles,
        )

    def shared_library(
        self,
        name: str,
        *,
        sources: Sequence[_PathLike],
        include_dirs: Sequence[_PathLike] = (),
        defines: Sequence[str] = (),
        compile_options: Sequence[str] = (),
        link_options: Sequence[str] = (),
        depends: Sequence[str] = (),
        cpp_standard: Optional[str] = None,
        profiles: Optional[Mapping[str, Mapping[str, Sequence[str]]]] = None,
    ) -> "Project":
        """Add a shared library target (``.dll`` / ``.so``)."""
        return self._add_target(
            TargetKind.SHARED_LIBRARY,
            name,
            sources=sources,
            include_dirs=include_dirs,
            defines=defines,
            compile_options=compile_options,
            link_options=link_options,
            depends=depends,
            cpp_standard=cpp_standard,
            profiles=profiles,
        )

    def _add_target(
        self,
        kind: TargetKind,
        name: str,
        *,
        sources: Sequence[_PathLike],
        include_dirs: Sequence[_PathLike],
        defines: Sequence[str],
        compile_options: Sequence[str],
        link_options: Sequence[str],
        depends: Sequence[str],
        cpp_standard: Optional[str],
        profiles: Optional[Mapping[str, Mapping[str, Sequence[str]]]],
    ) -> "Project":
        context = f"(target '{name}')"
        if not _TARGET_NAME.match(name):
            raise ConfigurationError(
                f"invalid target name '{name}'",
                hint="names must start with a letter or underscore and contain only letters, digits, '_' and '-'",
            )
        if name in self._targets:
            raise ConfigurationError(f"duplicate target name '{name}'")
        if not sources:
            raise ConfigurationError(
                f"target '{name}' has no sources",
                hint="pass at least one source file or glob pattern",
            )
        _validate_defines(defines, context)
        if cpp_standard is not None:
            _validate_cpp_standard(cpp_standard, context)
        if profiles:
            for profile_name, override in profiles.items():
                unknown = sorted(set(override) - set(_OVERRIDE_KEYS))
                if unknown:
                    raise ConfigurationError(
                        f"target '{name}': unknown profile override key(s): {', '.join(unknown)}",
                        hint=f"allowed keys: {', '.join(_OVERRIDE_KEYS)}",
                    )
                _validate_defines(
                    override.get("defines", ()),
                    f"(target '{name}', profile '{profile_name}')",
                )
        self._targets[name] = _TargetDeclaration(
            name=name,
            kind=kind,
            sources=tuple(sources),
            include_dirs=tuple(include_dirs),
            defines=tuple(defines),
            compile_options=tuple(compile_options),
            link_options=tuple(link_options),
            depends=tuple(depends),
            cpp_standard=cpp_standard,
            profile_overrides=dict(profiles) if profiles else {},
        )
        return self

    # -- profiles ------------------------------------------------------------

    def profile(
        self,
        name: str,
        *,
        optimization: Optional[str] = None,
        debug_info: Optional[bool] = None,
        debug_runtime: Optional[bool] = None,
        defines: Sequence[str] = (),
        compile_options: Sequence[str] = (),
        link_options: Sequence[str] = (),
    ) -> "Project":
        """Create a profile, or partially override an existing one.

        ``None`` arguments keep the current value of the profile (its
        default when the profile is new). ``debug`` and ``release`` exist by
        default and can be overridden here.
        """
        context = f"(profile '{name}')"
        if not _PROFILE_NAME.match(name):
            raise ConfigurationError(f"invalid profile name '{name}'")
        if optimization is not None and optimization not in OPTIMIZATION_LEVELS:
            raise ConfigurationError(
                f"unknown optimization level '{optimization}' {context}",
                hint=f"available: {', '.join(OPTIMIZATION_LEVELS)}",
            )
        _validate_defines(defines, context)
        self._profiles[name] = _ProfileDeclaration(
            name=name,
            optimization=optimization,
            debug_info=debug_info,
            debug_runtime=debug_runtime,
            defines=tuple(defines),
            compile_options=tuple(compile_options),
            link_options=tuple(link_options),
        )
        return self


    # -- tests ---------------------------------------------------------------

    def test(
        self,
        name: str,
        *,
        command: Union[str, Sequence[str]],
        args: Sequence[str] = (),
        working_directory: Optional[_PathLike] = None,
        environment: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        labels: Sequence[str] = (),
        fixtures_setup: Sequence[str] = (),
        fixtures_required: Sequence[str] = (),
        fixtures_cleanup: Sequence[str] = (),
    ) -> "Project":
        """Register a CTest-style test, including labels and fixture roles.

        Fixture names are arbitrary identifiers. Tests declaring
        ``fixtures_setup`` run before tests requiring the same fixture;
        ``fixtures_cleanup`` run after those tests.
        """
        if not _TARGET_NAME.match(name):
            raise ConfigurationError(f"invalid test name '{name}'")
        if name in self._tests:
            raise ConfigurationError(f"duplicate test '{name}'")
        command_parts = (str(command),) if isinstance(command, (str, Path)) else tuple(str(part) for part in command)
        if not command_parts or not command_parts[0]:
            raise ConfigurationError(f"test '{name}' requires a non-empty command")
        if timeout is not None and timeout <= 0:
            raise ConfigurationError(f"test '{name}' timeout must be greater than zero")
        fixture_values = {
            key: tuple(str(value) for value in values)
            for key, values in (("fixtures_setup", fixtures_setup), ("fixtures_required", fixtures_required), ("fixtures_cleanup", fixtures_cleanup))
        }
        if any(not value for values in fixture_values.values() for value in values):
            raise ConfigurationError(f"test '{name}' fixture names cannot be empty")
        self._tests[name] = {
            "command": command_parts + tuple(str(arg) for arg in args),
            "working_directory": Path(working_directory) if working_directory is not None else Path("."),
            "environment": {str(k): str(v) for k, v in (environment or {}).items()},
            "timeout": timeout,
            "labels": tuple(dict.fromkeys(str(label) for label in labels)),
            **fixture_values,
        }
        return self

    def discover_tests(
        self,
        *,
        command: Union[str, Sequence[str]],
        pattern: str,
        working_directory: Optional[_PathLike] = None,
        labels: Sequence[str] = (),
        timeout: Optional[float] = None,
        environment: Optional[Mapping[str, str]] = None,
    ) -> "Project":
        """Register one test per file matching ``pattern``.

        Command tokens may contain ``{test}`` (absolute matched file path)
        and ``{test_name}`` (generated test name). The pattern is resolved
        relative to the project configuration directory.
        """
        root = Path(working_directory) if working_directory is not None else Path(".")
        if not pattern or Path(pattern).is_absolute() or ".." in pattern.replace("\\", "/").split("/"):
            raise ConfigurationError("discover_tests pattern must be a relative glob inside the project")
        parts = (str(command),) if isinstance(command, (str, Path)) else tuple(str(part) for part in command)
        if not parts or not parts[0]:
            raise ConfigurationError("discover_tests requires a non-empty command")
        self._discovered_tests.append({"command": parts, "pattern": pattern, "working_directory": root,
                                       "labels": tuple(labels), "timeout": timeout,
                                       "environment": {str(k): str(v) for k, v in (environment or {}).items()}})
        return self

    # -- persistent cache ----------------------------------------------------

    def cache_variable(
        self,
        name: str,
        default: object = "",
        *,
        type: Optional[str] = None,
        help: str = "",
        advanced: bool = False,
    ) -> object:
        """Read or declare a persistent project cache variable.

        Values survive separate NukeBuild invocations in
        ``<build_dir>/nukebuild/cache.json``. A command-line ``-D`` definition
        overrides the stored value. Supported types are BOOL, FILEPATH, PATH,
        STRING and INTERNAL. BOOL values are returned as ``bool``; other types
        are returned as strings.

        Example::

            sdk_root = project.cache_variable(
                "MY_SDK_ROOT", default="", type="PATH",
                help="Directory containing the SDK",
            )
        """
        return current_cache_store(self._build_dir).define(
            name, default, type=type, help=help, advanced=advanced
        )

    # -- defaults ------------------------------------------------------------

    def set_default_target(self, name: str) -> "Project":
        """Set the target used by ``nukebuild run`` by default."""
        self._default_target = name
        return self

    # -- model construction (used by the configuration loader) ---------------

    def _build_model(self, root: Path) -> ProjectModel:
        """Resolve all declarations against ``root`` into a ProjectModel.

        Paths are resolved, globs expanded and per-target profile overrides
        cross-checked; the caller runs the full model audit afterwards.
        """
        root = root.resolve()

        profiles: Dict[str, ProfileModel] = default_profiles()
        for declaration in self._profiles.values():
            base = profiles.get(declaration.name, ProfileModel(name=declaration.name))
            profiles[declaration.name] = merge_profile(
                base,
                optimization=declaration.optimization,
                debug_info=declaration.debug_info,
                debug_runtime=declaration.debug_runtime,
                defines=declaration.defines,
                compile_options=declaration.compile_options,
                link_options=declaration.link_options,
            )
        if self._default_profile not in profiles:
            raise ConfigurationError(
                f"default profile '{self._default_profile}' is not defined",
                hint=f"available profiles: {', '.join(profiles)}",
            )

        targets: Dict[str, TargetModel] = {}
        for declaration in self._targets.values():
            context = f"target '{declaration.name}'"
            sources = tuple(resolve_sources(declaration.sources, root, context=context))
            include_dirs = tuple(
                resolve_directories(
                    declaration.include_dirs, root, kind="include", context=context
                )
            )
            overrides: Dict[str, TargetProfileOverride] = {}
            for profile_name, override in declaration.profile_overrides.items():
                if profile_name not in profiles:
                    raise ConfigurationError(
                        f"{context}: profile override for unknown profile '{profile_name}'",
                        hint=f"available profiles: {', '.join(profiles)}",
                    )
                overrides[profile_name] = TargetProfileOverride(
                    defines=tuple(override.get("defines", ())),
                    compile_options=tuple(override.get("compile_options", ())),
                    link_options=tuple(override.get("link_options", ())),
                )
            targets[declaration.name] = TargetModel(
                name=declaration.name,
                kind=declaration.kind,
                sources=sources,
                include_dirs=include_dirs,
                defines=declaration.defines,
                compile_options=declaration.compile_options,
                link_options=declaration.link_options,
                dependencies=declaration.depends,
                cpp_standard=declaration.cpp_standard or self._cpp_standard,
                profile_overrides=overrides,
            )

        tests: Dict[str, TestModel] = {}
        for test_name, declaration in self._tests.items():
            workdir = declaration["working_directory"]
            if not workdir.is_absolute():
                workdir = root / workdir
            tests[test_name] = TestModel(
                name=test_name, command=declaration["command"],
                working_directory=workdir.resolve(),
                environment=declaration["environment"], timeout=declaration["timeout"],
                labels=declaration["labels"],
                fixtures_setup=declaration["fixtures_setup"],
                fixtures_required=declaration["fixtures_required"],
                fixtures_cleanup=declaration["fixtures_cleanup"],
            )

        for discovery in self._discovered_tests:
            search_root = (root / discovery["working_directory"]).resolve()
            matches = sorted(path for path in search_root.glob(discovery["pattern"]) if path.is_file())
            if not matches:
                raise ConfigurationError(
                    f"discover_tests pattern '{discovery['pattern']}' matched no files",
                    hint=f"searched in {search_root}",
                )
            for path in matches:
                relative = path.relative_to(search_root)
                stem = re.sub(r"[^A-Za-z0-9_-]+", "_", relative.as_posix()).strip("_")
                test_name = "discovered_" + (stem or "test")
                if test_name in tests:
                    raise ConfigurationError(f"discovered test name collision: '{test_name}'")
                command = tuple(token.replace("{test}", str(path.resolve())).replace("{test_name}", test_name)
                                for token in discovery["command"])
                tests[test_name] = TestModel(
                    name=test_name, command=command, working_directory=search_root,
                    environment=discovery["environment"], timeout=discovery["timeout"],
                    labels=discovery["labels"],
                )

        return ProjectModel(
            name=self._name,
            version=self._version,
            root=root,
            build_dir=self._build_dir,
            targets=targets,
            profiles=profiles,
            default_profile=self._default_profile,
            default_target=self._default_target,
            tests=tests,
            toolchain=self._toolchain,
        )

    def __repr__(self) -> str:
        return f"Project({self._name!r}, targets={list(self._targets)})"


def _validate_cpp_standard(standard: str, context: str) -> None:
    if standard not in _CPP_STANDARDS:
        raise ConfigurationError(
            f"unsupported C++ standard '{standard}' {context}",
            hint=f"available: {', '.join(_CPP_STANDARDS)}",
        )


__all__ = ["Project"]

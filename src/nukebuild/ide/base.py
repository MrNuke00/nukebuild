"""Extensible development-environment contract.

A DevelopmentEnvironment owns the complete *IDE-facing* lifecycle: declaring
its capabilities, preparing IDE-specific files, wiring build/task commands,
configuring language intelligence, and generating native project files. It
never owns compilation itself; all build actions delegate to the NukeBuild
CLI, whose Toolchain layer is responsible for compiler/SDK process contexts.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

from nukebuild.model.project import ProjectModel
from nukebuild.toolchains.base import Toolchain


@dataclass(frozen=True)
class IntegrationResult:
    """Files and follow-up actions produced by one environment operation."""
    paths: Tuple[Path, ...] = ()
    notes: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "paths", tuple(Path(path) for path in self.paths))
        object.__setattr__(self, "notes", tuple(str(note) for note in self.notes))


class IntegrationRequest:
    """Immutable-in-intent inputs shared by all operations in one configure run."""
    def __init__(self, model: ProjectModel, *, force: bool = False, profile: Optional[str] = None,
                 toolchain_resolver: Callable[[], Toolchain]) -> None:
        self.model = model
        self.force = force
        self.profile = profile
        self._toolchain_resolver = toolchain_resolver
        self._toolchain: Optional[Toolchain] = None

    def toolchain(self) -> Toolchain:
        """Resolve and validate compiler details only when an operation needs them."""
        if self._toolchain is None:
            toolchain = self._toolchain_resolver()
            toolchain.validate()
            self._toolchain = toolchain
        return self._toolchain


@dataclass(frozen=True)
class EnvironmentTask:
    """IDE-neutral description of a task exposed by an environment.

    Providers translate this model into their native task schema. Keeping the
    semantic task identity here makes labels and commands consistent across
    editors without forcing their file formats to look alike.
    """
    name: str
    command: str = "nukebuild"
    arguments: Tuple[str, ...] = ()
    group: Optional[str] = None
    is_default: bool = False

    def __post_init__(self) -> None:
        name = str(self.name).strip()
        if not name:
            raise ValueError("environment task name cannot be empty")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "command", str(self.command))
        object.__setattr__(self, "arguments", tuple(str(arg) for arg in self.arguments))
        if self.group is not None:
            object.__setattr__(self, "group", str(self.group))

    @property
    def label(self) -> str:
        return f"nukebuild: {self.name}"


class IntegrationOperation:
    """One independently executable capability of a development environment."""
    __slots__ = ("attribute", "label")

    def __init__(self, attribute: str, label: str) -> None:
        self.attribute = attribute
        self.label = label

    def run(self, environment: "DevelopmentEnvironment", request: IntegrationRequest) -> IntegrationResult:
        return getattr(environment, self.attribute)(request)


INTEGRATION_OPERATIONS: Tuple[IntegrationOperation, ...] = (
    IntegrationOperation("configure_build_integration", "build integration"),
    IntegrationOperation("configure_intellisense", "IntelliSense"),
    IntegrationOperation("configure_project_integration", "project integration"),
)


@dataclass(frozen=True)
class EnvironmentConfiguration:
    """Summary of a complete environment configuration run."""
    environment_id: str
    results: Tuple[Tuple[str, IntegrationResult], ...]

    @property
    def paths(self) -> Tuple[Path, ...]:
        return tuple(path for _, result in self.results for path in result.paths)

    @property
    def notes(self) -> Tuple[str, ...]:
        return tuple(note for _, result in self.results for note in result.notes)


class DevelopmentEnvironment(abc.ABC):
    """Full IDE integration provider, extensible through subclassing.

    Implementations own IDE-specific discovery, native project/workspace
    formats, task labels, build integration, language intelligence and any
    supported project-system integration. The base class orchestrates the
    lifecycle and reports capabilities; it deliberately does not contain
    Visual Studio/VS Code/Zed conditionals.

    Compiler installation and process environment activation remain in the
    Toolchain layer. An IDE provider requests a validated Toolchain only for
    operations that need compiler-specific data. This prevents an editor
    adapter from duplicating MSVC/GCC environment discovery.
    """

    @property
    @abc.abstractmethod
    def identifier(self) -> str:
        """Stable registry key."""

    @property
    @abc.abstractmethod
    def description(self) -> str:
        """Human-readable IDE name."""

    def compilation_database_path(self, root: Path) -> Optional[Path]:
        """Return this IDE's database path when its integration is active.

        The CLI uses this hook to refresh generated databases after project
        configuration changes, without knowing any IDE-specific paths.
        """
        return None

    def project_files(self, root: Path) -> Tuple[Path, ...]:
        """Return project-local files identifying this IDE/workspace.

        Providers override this without requiring the IDE executable to be
        installed; an existing workspace is still valuable evidence.
        """
        return ()

    def detect(self) -> bool:
        """Whether this IDE appears installed/available on the current host.

        Providers may override this for diagnostics or auto-selection. Explicit
        generation remains possible even when detection is inconclusive.
        """
        return True

    def task_definitions(self, request: IntegrationRequest) -> Tuple[EnvironmentTask, ...]:
        """Return IDE-neutral tasks; providers translate them to native format."""
        return ()

    def configure_build_integration(self, request: IntegrationRequest) -> IntegrationResult:
        return IntegrationResult()

    def configure_intellisense(self, request: IntegrationRequest) -> IntegrationResult:
        return IntegrationResult()

    def configure_project_integration(self, request: IntegrationRequest) -> IntegrationResult:
        return IntegrationResult()

    def supported_operations(self) -> Tuple[IntegrationOperation, ...]:
        """Capabilities implemented by this provider, in stable contract order."""
        return tuple(
            operation for operation in INTEGRATION_OPERATIONS
            if getattr(type(self), operation.attribute) is not getattr(DevelopmentEnvironment, operation.attribute)
        )

    def configure(self, request: IntegrationRequest) -> EnvironmentConfiguration:
        """Run every supported operation as one deterministic configuration pass."""
        results = []
        for operation in self.supported_operations():
            result = operation.run(self, request)
            if not isinstance(result, IntegrationResult):
                raise TypeError(
                    f"{self.identifier}.{operation.attribute} must return IntegrationResult"
                )
            results.append((operation.label, result))
        return EnvironmentConfiguration(self.identifier, tuple(results))


__all__ = [
    "DevelopmentEnvironment", "EnvironmentConfiguration", "EnvironmentTask",
    "IntegrationOperation", "IntegrationRequest", "IntegrationResult",
    "INTEGRATION_OPERATIONS",
]

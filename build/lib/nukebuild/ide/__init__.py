"""Development-environment integrations for Visual Studio, VS Code and Zed.

The DevelopmentEnvironment ABC owns the IDE-facing configuration lifecycle:
capability declaration, shared task definitions, build integration, language
intelligence and native project generation. Providers translate shared
project/task models into each IDE's native files. The actual compiler process
environment (MSVC, GCC, Clang and SDK variables) remains the responsibility
of the Toolchain layer, avoiding duplicate compiler discovery in IDE plugins.
"""

from nukebuild.ide.base import (
    INTEGRATION_OPERATIONS,
    DevelopmentEnvironment,
    EnvironmentConfiguration,
    EnvironmentTask,
    IntegrationOperation,
    IntegrationRequest,
    IntegrationResult,
)
from nukebuild.ide.registry import (
    environment_identifiers,
    find_environment,
    register_environment,
    registered_environments,
)
from nukebuild.ide.visualstudio import VisualStudioEnvironment
from nukebuild.ide.vscode import VSCodeEnvironment
from nukebuild.ide.zed import ZedEnvironment

register_environment(ZedEnvironment())
register_environment(VSCodeEnvironment())
register_environment(VisualStudioEnvironment())

__all__ = [
    "INTEGRATION_OPERATIONS",
    "DevelopmentEnvironment",
    "EnvironmentConfiguration",
    "EnvironmentTask",
    "IntegrationOperation",
    "IntegrationRequest",
    "IntegrationResult",
    "VisualStudioEnvironment",
    "VSCodeEnvironment",
    "ZedEnvironment",
    "environment_identifiers",
    "find_environment",
    "register_environment",
    "registered_environments",
]

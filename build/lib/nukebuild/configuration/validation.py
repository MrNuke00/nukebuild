"""Model validation — the full audit run after loading.

Declaration-time checks in the public API give immediate, precisely located
feedback; this module re-checks the assembled model *and* aggregates every
problem into a single report, so one run surfaces everything at once.
"""

from __future__ import annotations

import re
from typing import List

from nukebuild.diagnostics.errors import ConfigurationError
from nukebuild.model.profile import OPTIMIZATION_LEVELS
from nukebuild.model.project import ProjectModel
from nukebuild.model.target import TargetKind
from nukebuild.model.toolchain import ToolchainId

_TARGET_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_PROFILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_DEFINE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(=.+)?$")
_CPP_STANDARDS = ("14", "17", "20", "23", "latest")


def validate_project(model: ProjectModel) -> List[str]:
    """Return every problem found in ``model``; an empty list means valid."""
    issues: List[str] = []

    if not _TARGET_NAME.match(model.name):
        issues.append(f"invalid project name '{model.name}'")
    if model.default_profile not in model.profiles:
        available = ", ".join(model.profiles) or "none"
        issues.append(f"default profile '{model.default_profile}' is not defined (available: {available})")

    for target in model.targets.values():
        label = f"target '{target.name}'"
        if not _TARGET_NAME.match(target.name):
            issues.append(f"{label}: invalid name")
        if not target.sources:
            issues.append(f"{label}: no source files")
        for dependency in target.dependencies:
            if dependency == target.name:
                issues.append(f"{label}: depends on itself")
            elif dependency not in model.targets:
                issues.append(f"{label}: unknown dependency '{dependency}'")
            elif model.targets[dependency].kind is TargetKind.EXECUTABLE:
                issues.append(f"{label}: dependency '{dependency}' is an executable; only libraries can be depended upon")
        for define in target.defines:
            if not _DEFINE.match(define):
                issues.append(f"{label}: invalid preprocessor definition '{define}' (expected NAME or NAME=value)")
        if target.cpp_standard is not None and target.cpp_standard not in _CPP_STANDARDS:
            issues.append(f"{label}: unsupported C++ standard '{target.cpp_standard}' (available: {', '.join(_CPP_STANDARDS)})")
        for profile_name, override in target.profile_overrides.items():
            if profile_name not in model.profiles:
                issues.append(f"{label}: profile override for unknown profile '{profile_name}'")
            for define in override.defines:
                if not _DEFINE.match(define):
                    issues.append(f"{label}: invalid definition '{define}' in profile override '{profile_name}'")

    test_names = set()
    fixture_setups = {fixture for test in model.tests.values() for fixture in test.fixtures_setup}
    for test in model.tests.values():
        if not _TARGET_NAME.match(test.name):
            issues.append(f"test '{test.name}': invalid name")
        if test.name in test_names:
            issues.append(f"duplicate test name '{test.name}'")
        test_names.add(test.name)
        if not test.command or not test.command[0]:
            issues.append(f"test '{test.name}': command is empty")
        target_name = test.command[0]
        if target_name in model.targets and model.targets[target_name].kind is not TargetKind.EXECUTABLE:
            issues.append(f"test '{test.name}': command target '{target_name}' is not an executable")
        if test.timeout is not None and test.timeout <= 0:
            issues.append(f"test '{test.name}': timeout must be greater than zero")
        if any(not label for label in test.labels):
            issues.append(f"test '{test.name}': labels cannot be empty")
        for fixture in test.fixtures_required:
            if fixture not in fixture_setups:
                issues.append(f"test '{test.name}': required fixture '{fixture}' has no setup test")
        for fixture in test.fixtures_cleanup:
            if fixture not in fixture_setups:
                issues.append(f"test '{test.name}': cleanup fixture '{fixture}' has no setup test")
        if set(test.fixtures_setup) & set(test.fixtures_required):
            issues.append(f"test '{test.name}': a fixture cannot be both set up and required by the same test")

    for profile in model.profiles.values():
        label = f"profile '{profile.name}'"
        if not _PROFILE_NAME.match(profile.name):
            issues.append(f"{label}: invalid name")
        if profile.optimization is not None and profile.optimization not in OPTIMIZATION_LEVELS:
            issues.append(f"{label}: unknown optimization level '{profile.optimization}' (available: {', '.join(OPTIMIZATION_LEVELS)})")
        for define in profile.defines:
            if not _DEFINE.match(define):
                issues.append(f"{label}: invalid preprocessor definition '{define}'")

    if model.default_target is not None:
        if model.default_target not in model.targets:
            issues.append(f"default target '{model.default_target}' is not defined")
        elif model.targets[model.default_target].kind is not TargetKind.EXECUTABLE:
            issues.append(f"default target '{model.default_target}' is not an executable")

    if model.toolchain is not None and model.toolchain not in {member.value for member in ToolchainId}:
        available = ", ".join(member.value for member in ToolchainId)
        issues.append(f"invalid toolchain '{model.toolchain}' (available: {available})")

    return issues


def ensure_valid(model: ProjectModel) -> None:
    """Raise :class:`ConfigurationError` listing every problem if invalid."""
    issues = validate_project(model)
    if issues:
        details = "\n".join(f"  - {issue}" for issue in issues)
        raise ConfigurationError(f"the project configuration has {len(issues)} problem(s):\n{details}")


__all__ = ["ensure_valid", "validate_project"]

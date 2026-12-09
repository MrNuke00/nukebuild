"""Internal project data model: ProjectModel, TargetModel, ProfileModel, output layout."""

from nukebuild.model.layout import OutputLayout
from nukebuild.model.profile import OPTIMIZATION_LEVELS, ProfileModel, default_profiles, merge_profile
from nukebuild.model.project import ProjectModel
from nukebuild.model.target import TargetKind, TargetModel, TargetProfileOverride
from nukebuild.model.toolchain import ToolchainId
from nukebuild.model.test import TestModel

__all__ = [
    "OPTIMIZATION_LEVELS",
    "OutputLayout",
    "ProfileModel",
    "ProjectModel",
    "TargetKind",
    "TargetModel",
    "TargetProfileOverride",
    "TestModel",
    "ToolchainId",
    "default_profiles",
    "merge_profile",
]

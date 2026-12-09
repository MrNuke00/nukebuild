"""Unit tests for the build planner."""

from __future__ import annotations

from pathlib import Path

import pytest

from nukebuild.configuration import load_config
from nukebuild.diagnostics.errors import ConfigurationError
from nukebuild.planner.plan import ActionKind, BuildPlanner
from tests.conftest import write_project
from tests.unit.fakes import FakeToolchain

MODEL_CONFIG = """
    from nukebuild import Project

    project = Project("planproj")

    project.profile("release", defines=["NDEBUG"])
    project.static_library(
        "core", sources=["src/core.cpp"], include_dirs=["include"], defines=["CORE=1"]
    )
    project.static_library("extra", sources=["src/core.cpp"])
    project.executable(
        "app",
        sources=["src/main.cpp"],
        depends=["core"],
        cpp_standard="20",
        profiles={"release": {"defines": ["APP_FAST=1"]}},
    )
"""

MODEL_FILES = {
    "src/core.cpp": "int core() { return 1; }",
    "src/main.cpp": "int main() { return 0; }",
    "include/core.h": "#pragma once",
}


@pytest.fixture
def planner(project_root: Path) -> BuildPlanner:
    config = write_project(project_root, MODEL_CONFIG, MODEL_FILES)
    model = load_config(config)
    return BuildPlanner(model, FakeToolchain())


class TestPlanStructure:
    def test_action_kinds_in_dependency_order(self, planner: BuildPlanner):
        plan = planner.plan()
        kinds = [action.kind for action in plan.actions]
        assert kinds == [
            ActionKind.COMPILE,   # core/src_core.cpp
            ActionKind.ARCHIVE,   # core
            ActionKind.COMPILE,   # extra/src_core.cpp
            ActionKind.ARCHIVE,   # extra
            ActionKind.COMPILE,   # app/src_main.cpp
            ActionKind.LINK,      # app
        ]

    def test_link_command_contains_objects_and_dependency_library(self, planner: BuildPlanner):
        plan = planner.plan()
        link = plan.actions[-1]
        assert link.target == "app"
        assert link.output.name == "app"
        core_library = [a for a in plan.actions if a.target == "core" and a.kind is ActionKind.ARCHIVE][0].output
        assert str(core_library) in link.command
        for object_path in link.inputs:
            assert str(object_path) in link.command

    def test_transitive_dependency_libraries_are_linked(self, project_root: Path):
        config = write_project(
            project_root,
            """
            from nukebuild import Project
            project = Project("transitive_link")
            project.static_library("base", sources=["base.cpp"])
            project.static_library("middle", sources=["middle.cpp"], depends=["base"])
            project.executable("app", sources=["main.cpp"], depends=["middle"])
            """,
            {
                "base.cpp": "int base() { return 0; }",
                "middle.cpp": "int middle() { return 0; }",
                "main.cpp": "int main() { return 0; }",
            },
        )
        plan = BuildPlanner(load_config(config), FakeToolchain()).plan()
        app_link = next(a for a in plan.link_actions if a.target == "app")
        library_names = [path.name for path in app_link.settings.libraries]
        assert library_names == ["middle.a", "base.a"]

    def test_output_paths_follow_the_layout(self, planner: BuildPlanner):
        plan = planner.plan()
        root = plan.layout.project_root
        object_file = plan.compile_actions[0].output
        assert str(object_file.relative_to(root)).replace("\\", "/") == (
            "Build/nukebuild/gcc/debug/obj/core/src_core.cpp.o"
        )
        archive = [a for a in plan.actions if a.kind is ActionKind.ARCHIVE and a.target == "core"][0]
        assert str(archive.output.relative_to(root)).replace("\\", "/") == "Build/nukebuild/gcc/debug/lib/core.a"
        link = plan.actions[-1]
        assert str(link.output.relative_to(root)).replace("\\", "/") == "Build/nukebuild/gcc/debug/bin/app"

    def test_profile_changes_output_directory(self, planner: BuildPlanner):
        debug_link = planner.plan().actions[-1].output
        release_link = planner.plan(profile="release").actions[-1].output
        assert "debug" in str(debug_link)
        assert "release" in str(release_link)


class TestSettingsResolution:
    def test_debug_settings_flow_into_the_command(self, planner: BuildPlanner):
        plan = planner.plan()
        app_compile = [a for a in plan.compile_actions if a.target == "app"][0]
        command = app_compile.command
        assert command[0] == "fakecc"
        assert "-g" in command              # debug_info
        assert "-O0" in command             # optimization "none"
        assert "-std=c++20" in command       # target standard

    def test_release_settings_merge_target_profile_override(self, planner: BuildPlanner):
        plan = planner.plan(profile="release")
        app_compile = [a for a in plan.compile_actions if a.target == "app"][0]
        command = list(app_compile.command)
        assert "-O2" in command
        assert "-g" not in command
        assert "NDEBUG" in command           # profile define
        assert "APP_FAST=1" in command       # per-target override
        core_compile = [a for a in plan.compile_actions if a.target == "core"][0]
        assert "CORE=1" in core_compile.command
        assert "NDEBUG" in core_compile.command
        assert "APP_FAST=1" not in core_compile.command


    def test_include_directories_propagate_through_transitive_dependencies(self, project_root: Path):
        config = write_project(
            project_root,
            """
            from nukebuild import Project
            project = Project("transitive")
            project.static_library("base", sources=["base.cpp"], include_dirs=["base_include"])
            project.static_library("middle", sources=["middle.cpp"], include_dirs=["middle_include"], depends=["base"])
            project.executable("app", sources=["main.cpp"], depends=["middle"])
            """,
            {
                "base.cpp": "int base() { return 0; }",
                "middle.cpp": "int middle() { return 0; }",
                "main.cpp": "int main() { return 0; }",
                "base_include/base.h": "#pragma once",
                "middle_include/middle.h": "#pragma once",
            },
        )
        plan = BuildPlanner(load_config(config), FakeToolchain()).plan()
        app_compile = next(a for a in plan.compile_actions if a.target == "app")
        command = list(app_compile.command)
        include_values = [command[i + 1] for i, value in enumerate(command[:-1]) if value == "-I"]
        assert any("middle_include" in value for value in include_values)
        assert any("base_include" in value for value in include_values)

    def test_include_directories_reach_the_command(self, planner: BuildPlanner):
        plan = planner.plan()
        core_compile = [a for a in plan.compile_actions if a.target == "core"][0]
        command = list(core_compile.command)
        assert "-I" in command
        index = command.index("-I")
        assert "include" in command[index + 1]
        app_compile = [a for a in plan.compile_actions if a.target == "app"][0]
        assert "-I" in app_compile.command
        app_include_index = app_compile.command.index("-I")
        assert "include" in app_compile.command[app_include_index + 1]


class TestPlanSelection:
    def test_selecting_a_target_limits_the_plan(self, planner: BuildPlanner):
        plan = planner.plan(targets=["app"])
        assert sorted({action.target for action in plan.actions}) == ["app", "core"]
        assert "extra" not in {action.target for action in plan.actions}

    def test_unknown_profile_is_a_clear_error(self, planner: BuildPlanner):
        with pytest.raises(ConfigurationError) as excinfo:
            planner.plan(profile="asan")
        message = str(excinfo.value)
        assert "unknown profile 'asan'" in message
        assert "available: debug, release" in message


class TestPlanInspection:
    def test_describe_lists_every_action(self, planner: BuildPlanner):
        text = planner.plan().describe()
        assert "plan: planproj" in text
        assert "profile 'debug'" in text
        assert "[compile] C++ src/core.cpp" in text
        assert "[archive] core" in text
        assert "[link] app" in text
        assert "3 compile, 2 archive, 1 link" in text

    def test_fake_toolchain_commands_are_expanded_by_default(self, planner: BuildPlanner):
        plan = planner.plan()
        for action in plan.actions:
            assert action.command == action.expanded_command
            assert action.response_files == ()

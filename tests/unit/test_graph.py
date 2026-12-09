"""Unit tests for the build graph."""

from __future__ import annotations

from pathlib import Path

import pytest

from nukebuild import Project
from nukebuild.diagnostics.errors import GraphError
from nukebuild.graph.build_graph import BuildGraph
from tests.conftest import write_project


def build_model(project_root: Path, config: str, files=None):
    config_path = write_project(project_root, config, files or {"a.cpp": "int x;"})
    from nukebuild.configuration import load_config

    return load_config(config_path)


class TestOrdering:
    def test_dependencies_come_first(self, project_root: Path):
        model = build_model(
            project_root,
            """
            from nukebuild import Project
            project = Project("p")
            project.executable("app", sources=["a.cpp"], depends=["core"])
            project.static_library("core", sources=["a.cpp"])
            """,
        )
        order = BuildGraph(model).topological_order()
        assert order.index("core") < order.index("app")

    def test_order_is_deterministic(self, project_root: Path):
        model = build_model(
            project_root,
            """
            from nukebuild import Project
            project = Project("p")
            project.executable("a", sources=["a.cpp"], depends=["core"])
            project.executable("b", sources=["a.cpp"], depends=["core"])
            project.static_library("core", sources=["a.cpp"])
            """,
        )
        graph = BuildGraph(model)
        assert graph.topological_order() == graph.topological_order()
        assert graph.topological_order() == ["core", "a", "b"]

    def test_transitive_dependencies(self, project_root: Path):
        model = build_model(
            project_root,
            """
            from nukebuild import Project
            project = Project("p")
            project.executable("app", sources=["a.cpp"], depends=["gui"])
            project.static_library("gui", sources=["a.cpp"], depends=["core"])
            project.static_library("core", sources=["a.cpp"])
            """,
        )
        graph = BuildGraph(model)
        assert graph.closure(["app"]) == {"app", "gui", "core"}
        assert graph.order_for(["app"]) == ["core", "gui", "app"]

    def test_selecting_a_target_limits_the_plan(self, project_root: Path):
        model = build_model(
            project_root,
            """
            from nukebuild import Project
            project = Project("p")
            project.static_library("left", sources=["a.cpp"])
            project.static_library("right", sources=["a.cpp"])
            project.executable("app", sources=["a.cpp"], depends=["left"])
            """,
        )
        graph = BuildGraph(model)
        assert graph.order_for(["app"]) == ["left", "app"]
        assert set(graph.order_for()) == {"left", "right", "app"}

    def test_unknown_requested_target_lists_available(self, project_root: Path):
        model = build_model(
            project_root,
            """
            from nukebuild import Project
            project = Project("p")
            project.executable("app", sources=["a.cpp"])
            """,
        )
        with pytest.raises(GraphError) as excinfo:
            BuildGraph(model).order_for(["ghost"])
        message = str(excinfo.value)
        assert "unknown target(s): ghost" in message
        assert "available: app" in message


class TestCycles:
    def _model_with_targets(self, dependencies: dict):
        """Build a model directly, bypassing loader validation.

        The loader's audit already rejects missing/self dependencies with a
        configuration error; these tests verify the graph's own defenses for
        programmatically built models (defense in depth).
        """
        from nukebuild.model.profile import ProfileModel
        from nukebuild.model.project import ProjectModel
        from nukebuild.model.target import TargetKind, TargetModel

        source = Path("/tmp/nukebuild-graph-fake/a.cpp")
        targets = {
            name: TargetModel(
                name=name,
                kind=TargetKind.STATIC_LIBRARY,
                sources=(source,),
                include_dirs=(),
                defines=(),
                compile_options=(),
                link_options=(),
                dependencies=tuple(deps),
                cpp_standard=None,
            )
            for name, deps in dependencies.items()
        }
        return ProjectModel(
            name="graph-proj",
            version="1.0.0",
            root=Path("/tmp/nukebuild-graph-fake"),
            build_dir=Path("Build"),
            targets=targets,
            profiles={"debug": ProfileModel(name="debug")},
            default_profile="debug",
        )

    def test_cycle_is_detected_with_exact_path(self, project_root: Path):
        model = self._model_with_targets({"a": ["b"], "b": ["c"], "c": ["a"]})
        graph = BuildGraph(model)
        with pytest.raises(GraphError) as excinfo:
            graph.topological_order()
        assert "circular dependency detected" in str(excinfo.value)
        assert "a -> b -> c -> a" in str(excinfo.value)

    def test_self_dependency(self, project_root: Path):
        model = self._model_with_targets({"loop": ["loop"]})
        with pytest.raises(GraphError, match="circular dependency detected: loop -> loop"):
            BuildGraph(model).topological_order()

    def test_unknown_dependency_raises_at_construction(self, project_root: Path):
        model = self._model_with_targets({"app": ["ghost"]})
        with pytest.raises(GraphError, match="unknown target 'ghost'"):
            BuildGraph(model)


class TestStages:
    def test_independent_targets_share_a_stage(self, project_root: Path):
        model = build_model(
            project_root,
            """
            from nukebuild import Project
            project = Project("p")
            project.static_library("one", sources=["a.cpp"])
            project.static_library("two", sources=["a.cpp"])
            project.executable("app", sources=["a.cpp"], depends=["one", "two"])
            """,
        )
        stages = BuildGraph(model).stages()
        assert stages == [["one", "two"], ["app"]]

    def test_chain_gets_one_stage_per_level(self, project_root: Path):
        model = build_model(
            project_root,
            """
            from nukebuild import Project
            project = Project("p")
            project.static_library("core", sources=["a.cpp"])
            project.static_library("gui", sources=["a.cpp"], depends=["core"])
            project.executable("app", sources=["a.cpp"], depends=["gui"])
            """,
        )
        assert BuildGraph(model).stages() == [["core"], ["gui"], ["app"]]

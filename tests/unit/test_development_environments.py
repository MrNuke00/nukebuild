"""Tests for the development environment contract and its registry."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nukebuild.cli.main import main
from nukebuild.configuration import load_config
from nukebuild.diagnostics.errors import NukeBuildError, ToolchainError
from nukebuild.ide import (
    DevelopmentEnvironment,
    EnvironmentTask,
    IntegrationRequest,
    IntegrationResult,
    environment_identifiers,
    find_environment,
    register_environment,
)
from nukebuild.ide import registry as ide_registry
from nukebuild.ide.base import INTEGRATION_OPERATIONS
from tests.conftest import write_project
from tests.msvc_fakes import FakeVisualStudio

CONFIG = """
    from nukebuild import Project

    project = Project("envproj")

    project.static_library("core", sources=["src/core.cpp"], include_dirs=["include"], defines=["CORE=1"])
    project.executable("app", sources=["src/main.cpp"], include_dirs=["include"], depends=["core"])
"""

FILES = {
    "src/core.cpp": "int core() { return 1; }\n",
    "src/main.cpp": "int main() { return 0; }\n",
    "include/core.h": "#pragma once\n",
}


@pytest.fixture
def model(tmp_path: Path):
    config = write_project(tmp_path / "proj", CONFIG, FILES)
    return load_config(config)


class TestRegistry:
    def test_vscode_detection_handles_missing_path_executable(self, monkeypatch, tmp_path):
        from nukebuild.ide import vscode

        monkeypatch.setattr(vscode.shutil, "which", lambda _name: None)
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "Program Files"))
        executable = tmp_path / "Programs" / "Microsoft VS Code" / "Code.exe"
        executable.parent.mkdir(parents=True)
        executable.touch()

        assert find_environment("vscode").detect() is True

    def test_vscode_detection_returns_false_when_not_installed(self, monkeypatch, tmp_path):
        from nukebuild.ide import vscode

        monkeypatch.setattr(vscode.shutil, "which", lambda _name: None)
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
        monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "Program Files"))

        assert find_environment("vscode").detect() is False

    def test_builtin_environments_are_registered(self):
        assert environment_identifiers() == ("zed", "vscode", "visualstudio")
        for identifier in environment_identifiers():
            environment = find_environment(identifier)
            assert environment.identifier == identifier
            assert environment.description

    def test_unknown_environment_is_a_clear_error(self):
        with pytest.raises(NukeBuildError) as excinfo:
            find_environment("nope")
        message = str(excinfo.value)
        assert "unknown development environment 'nope'" in message
        for identifier in environment_identifiers():
            assert identifier in message

    def test_duplicate_registration_is_refused(self):
        with pytest.raises(ValueError):
            register_environment(find_environment("zed"))


class TestContract:
    def test_integration_result_normalizes_inputs_and_is_immutable(self, tmp_path: Path):
        path = tmp_path / "generated.json"
        result = IntegrationResult(paths=[path], notes=["generated"])

        assert result.paths == (path,)
        assert result.notes == ("generated",)
        assert isinstance(result.paths, tuple)
        assert isinstance(result.notes, tuple)
        with pytest.raises(AttributeError):
            result.paths.append(tmp_path / "other.json")
        with pytest.raises((AttributeError, TypeError)):
            result.paths = ()

    def test_operations_are_separate_capabilities(self):
        attributes = [operation.attribute for operation in INTEGRATION_OPERATIONS]
        assert len(attributes) == len(set(attributes))
        for attribute in attributes:
            assert callable(getattr(DevelopmentEnvironment, attribute))

    def test_unimplemented_operations_default_to_not_supported(self, model):
        class Bare(DevelopmentEnvironment):
            @property
            def identifier(self) -> str:
                return "bare"

            @property
            def description(self) -> str:
                return "Bare"

        environment = Bare()
        assert environment.supported_operations() == ()
        request = IntegrationRequest(
            model, toolchain_resolver=lambda: pytest.fail("must never resolve")
        )
        for operation in INTEGRATION_OPERATIONS:
            assert operation.run(environment, request) == IntegrationResult()

    def test_task_definitions_use_shared_labels_for_vscode_and_zed(self, model):
        request = IntegrationRequest(model, toolchain_resolver=lambda: pytest.fail("tasks must not resolve a toolchain"))
        expected = ["nukebuild: build", "nukebuild: rebuild", "nukebuild: clean", "nukebuild: run"]
        for identifier in ("vscode", "zed"):
            tasks = find_environment(identifier).task_definitions(request)
            assert [task.label for task in tasks] == expected
            assert tasks[0].group == "build"
            assert tasks[0].is_default is True

    def test_configure_runs_all_supported_operations_and_collects_results(self, model, tmp_path):
        class MultiOperationEnvironment(DevelopmentEnvironment):
            @property
            def identifier(self):
                return "multi"

            @property
            def description(self):
                return "Multi"

            def configure_build_integration(self, request):
                path = request.model.root / "tasks.json"
                path.write_text("{}", encoding="utf-8")
                return IntegrationResult(paths=(path,), notes=("tasks ready",))

            def configure_intellisense(self, request):
                return IntegrationResult(notes=("intellisense ready",))

        request = IntegrationRequest(model, toolchain_resolver=lambda: pytest.fail("no compiler required"))
        result = MultiOperationEnvironment().configure(request)
        assert result.environment_id == "multi"
        assert [label for label, _ in result.results] == ["build integration", "IntelliSense"]
        assert result.paths == (model.root / "tasks.json",)
        assert result.notes == ("tasks ready", "intellisense ready")

    def test_supported_operations_are_reported_per_environment(self):
        operations_of = {
            identifier: [op.attribute for op in find_environment(identifier).supported_operations()]
            for identifier in environment_identifiers()
        }
        assert operations_of["zed"] == ["configure_build_integration", "configure_intellisense"]
        assert operations_of["vscode"] == ["configure_build_integration", "configure_intellisense"]
        assert operations_of["visualstudio"] == ["configure_project_integration"]


class TestPerOperationRequirements:
    def test_zed_task_generation_operation_needs_no_toolchain(self, model):
        """The task-file operation remains independent of compiler discovery."""

        def no_compiler():
            raise AssertionError("task generation must not resolve a toolchain")

        request = IntegrationRequest(model, toolchain_resolver=no_compiler)
        result = find_environment("zed").configure_build_integration(request)
        assert len(result.paths) == 1
        assert result.paths[0].is_file()

    def test_zed_intellisense_needs_compiler_information(self, model):
        def no_compiler():
            raise ToolchainError("no usable C++ toolchain found on this system")

        request = IntegrationRequest(model, toolchain_resolver=no_compiler)
        with pytest.raises(ToolchainError):
            find_environment("zed").configure_intellisense(request)

    def test_intellisense_needs_compiler_information(self, model):
        def no_compiler():
            raise ToolchainError("no usable C++ toolchain found on this system")

        request = IntegrationRequest(model, toolchain_resolver=no_compiler)
        with pytest.raises(ToolchainError):
            find_environment("vscode").configure_intellisense(request)

    def test_the_toolchain_is_resolved_once_and_shared(self, model, tmp_path: Path):
        toolchain = FakeVisualStudio(tmp_path / "fake-vs").toolchain()
        calls = []

        def counting_resolver():
            calls.append(1)
            return toolchain

        request = IntegrationRequest(model, toolchain_resolver=counting_resolver)
        vscode = find_environment("vscode")
        for operation in vscode.supported_operations():
            operation.run(vscode, request)
        assert len(calls) == 1  # both operations share one cached resolution


class JournalEnvironment(DevelopmentEnvironment):
    """A minimal integration used to prove the extensibility contract."""

    @property
    def identifier(self) -> str:
        return "journal"

    @property
    def description(self) -> str:
        return "Journal"

    def configure_build_integration(self, request: IntegrationRequest) -> IntegrationResult:
        path = request.model.root / ".journal.json"
        path.write_text(json.dumps({"project": request.model.name}), encoding="utf-8")
        return IntegrationResult(paths=[path], notes=["journal tasks invoke 'nukebuild'"])


class TestAddingEnvironments:
    def test_a_new_environment_needs_no_core_changes(self, model, monkeypatch, capsys):
        """The extensibility contract: implement the base class, register it,
        and the CLI generates for it — no NukeBuild core component changes."""
        monkeypatch.setitem(
            ide_registry._ENVIRONMENTS, "journal", JournalEnvironment()
        )
        monkeypatch.chdir(model.root)

        assert main(["ide", "generate", "journal"]) == 0
        generated = json.loads((model.root / ".journal.json").read_text())
        assert generated["project"] == "envproj"
        output = capsys.readouterr().out
        assert f"generated build integration in {model.root / '.journal.json'}" in output
        assert "journal tasks invoke 'nukebuild'" in output
        assert "Journal integration generated" in output

    def test_an_environment_supporting_nothing_fails_clearly(self, model, monkeypatch, capsys):
        class PassiveEnvironment(DevelopmentEnvironment):
            @property
            def identifier(self) -> str:
                return "passive"

            @property
            def description(self) -> str:
                return "Passive"

        monkeypatch.setitem(
            ide_registry._ENVIRONMENTS, "passive", PassiveEnvironment()
        )
        monkeypatch.chdir(model.root)

        assert main(["ide", "generate", "passive"]) == 1
        assert "supports no operations" in capsys.readouterr().err

    def test_cli_choices_come_from_the_registry(self, monkeypatch):
        from nukebuild.cli.main import build_parser

        monkeypatch.setitem(
            ide_registry._ENVIRONMENTS, "journal", JournalEnvironment()
        )
        parser = build_parser()
        args = parser.parse_args(["ide", "generate", "journal"])
        assert args.ide == "journal"
        with pytest.raises(SystemExit):
            parser.parse_args(["ide", "generate", "unregistered"])

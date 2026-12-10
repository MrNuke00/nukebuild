"""Tests for compile_commands.json generation and all IDE integrations."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from nukebuild.cli.main import main
from tests.conftest import GCC_AVAILABLE, requires_gcc, write_project
from tests.msvc_fakes import FakeVisualStudio

IDE_CONFIG = """
    from nukebuild import Project

    project = Project("ideproj")

    project.static_library("core", sources=["src/core.cpp"], include_dirs=["include"], defines=["CORE=1"])
    project.executable(
        "app",
        sources=["src/main.cpp"],
        include_dirs=["include"],
        depends=["core"],
        cpp_standard="20",
    )
"""

IDE_FILES = {
    "src/core.cpp": "int core() { return 1; }\n",
    "src/main.cpp": "int main() { return 0; }\n",
    "include/core.h": "#pragma once\n",
}


@pytest.fixture
def project(tmp_path: Path, monkeypatch) -> Path:
    config = write_project(tmp_path / "proj", IDE_CONFIG, IDE_FILES)
    monkeypatch.chdir(config.parent)
    return config.parent


class TestCompilationDatabase:
    @requires_gcc
    def test_compdb_generates_the_actual_commands(self, project: Path):
        assert main(["compdb", "--toolchain", "gcc"]) == 0
        database = project / "compile_commands.json"
        assert database.is_file()
        entries = json.loads(database.read_text())
        assert len(entries) == 2  # one per translation unit
        for entry in entries:
            assert Path(entry["directory"]) == project.resolve()
            assert entry["file"].endswith(".cpp")
            # The actual compiler of the active toolchain (g++/clang++/cl.exe)
            compiler_name = Path(entry["arguments"][0]).name.casefold()
            assert compiler_name in {
                "g++", "g++.exe", "g++.cmd", "clang++", "clang++.exe",
                "clang++.cmd", "cl.exe", "clang-cl.exe",
            }
            assert entry["file"] in entry["arguments"]  # the TU is compiled
        files = [Path(entry["file"]).name for entry in entries]
        assert sorted(files) == ["core.cpp", "main.cpp"]

    @requires_gcc
    def test_compdb_arguments_reflect_the_real_flags(self, project: Path):
        assert main(["compdb", "--toolchain", "gcc", "--profile", "release"]) == 0
        entries = json.loads((project / "compile_commands.json").read_text())
        release_entry = entries[0]["arguments"]
        # release profile intent mapped to the toolchain's real flag
        assert "-O2" in release_entry or "/O2" in release_entry

    @requires_gcc
    def test_compdb_respects_output_path(self, project: Path):
        assert main(["compdb", "--toolchain", "gcc", "--output", str(project / "db" / "custom.json")]) == 0
        assert (project / "db" / "custom.json").is_file()


class TestZedIntegration:
    @requires_gcc
    def test_generates_tasks_that_invoke_the_cli(self, project: Path):
        assert main(["ide", "generate", "zed"]) == 0
        tasks = json.loads((project / ".zed" / "tasks.json").read_text())
        labels = [task["label"] for task in tasks]
        assert labels == [
            "nukebuild: build",
            "nukebuild: rebuild",
            "nukebuild: clean",
            "nukebuild: run",
        ]
        for task in tasks:
            assert task["command"] == "nukebuild"
            assert task["cwd"] == "$ZED_WORKTREE_ROOT"

    @requires_gcc
    def test_generates_clangd_database_and_project_settings(self, project: Path):
        assert main(["ide", "generate", "zed"]) == 0
        database = project / ".zed" / "compile_commands.json"
        settings = json.loads((project / ".zed" / "settings.json").read_text())
        entries = json.loads(database.read_text())
        assert len(entries) == 2
        assert all(entry["file"].endswith(".cpp") for entry in entries)
        arguments = settings["lsp"]["clangd"]["binary"]["arguments"]
        assert "--compile-commands-dir=.zed" in arguments

    @requires_gcc
    def test_build_plan_refresh_updates_existing_ide_databases(self, project: Path):
        from argparse import Namespace
        from nukebuild.cli.commands import _refresh_existing_ide_compilation_databases

        assert main(["ide", "generate", "zed"]) == 0
        assert main(["ide", "generate", "vscode"]) == 0

        config = project / "build.py"
        source = config.read_text()
        (project / "extra").mkdir()
        config.write_text(source.replace('include_dirs=["include"]', 'include_dirs=["include", "extra"]'))

        args = Namespace(profile=None, toolchain=None, rediscover=False)
        from nukebuild.configuration import load_config
        model = load_config(config)
        _refresh_existing_ide_compilation_databases(args, model)

        for database in (project / ".zed" / "compile_commands.json", project / ".vscode" / "compile_commands.json"):
            entries = json.loads(database.read_text())
            assert any("extra" in " ".join(entry["arguments"]) for entry in entries)

    @requires_gcc
    def test_merging_preserves_user_zed_settings(self, project: Path):
        settings_path = project / ".zed" / "settings.json"
        settings_path.parent.mkdir(parents=True)
        settings_path.write_text(json.dumps({"ui_font_size": 16, "lsp": {"clangd": {"binary": {"arguments": ["--background-index"]}}}}))
        assert main(["ide", "generate", "zed"]) == 0
        settings = json.loads(settings_path.read_text())
        assert settings["ui_font_size"] == 16
        args = settings["lsp"]["clangd"]["binary"]["arguments"]
        assert "--background-index" in args
        assert "--compile-commands-dir=.zed" in args

    def test_merging_preserves_user_tasks(self, project: Path):
        user_file = project / ".zed" / "tasks.json"
        user_file.parent.mkdir(parents=True)
        user_file.write_text(json.dumps([{"label": "my own task", "command": "echo"}]))
        assert main(["ide", "generate", "zed"]) == 0
        tasks = json.loads(user_file.read_text())
        labels = [task["label"] for task in tasks]
        assert "my own task" in labels
        assert "nukebuild: build" in labels

    def test_regeneration_does_not_duplicate(self, project: Path):
        assert main(["ide", "generate", "zed"]) == 0
        assert main(["ide", "generate", "zed"]) == 0
        tasks = json.loads((project / ".zed" / "tasks.json").read_text())
        assert len(tasks) == 4

    def test_unparseable_existing_file_is_refused(self, project: Path, capsys):
        user_file = project / ".zed" / "tasks.json"
        user_file.parent.mkdir(parents=True)
        user_file.write_text("{not json")
        assert main(["ide", "generate", "zed"]) == 1
        assert "cannot parse" in capsys.readouterr().err
        assert user_file.read_text() == "{not json"  # never touched
        # --force replaces it
        assert main(["ide", "generate", "zed", "--force"]) == 0
        tasks = json.loads(user_file.read_text())
        assert len(tasks) == 4


class TestVsCodeIntegration:
    @requires_gcc
    def test_generates_tasks_with_problem_matchers(self, project: Path):
        from nukebuild.ide.vscode import problem_matcher
        from nukebuild.toolchains.registry import resolve_toolchain

        assert main(["--toolchain", "gcc", "ide", "generate", "vscode"]) == 0
        tasks_file = json.loads((project / ".vscode" / "tasks.json").read_text())
        assert tasks_file["version"] == "2.0.0"
        build = next(t for t in tasks_file["tasks"] if t["label"] == "nukebuild: build")
        assert build["command"] == "nukebuild"
        assert build["group"] == {"kind": "build", "isDefault": True}
        # The matcher matches the *active* toolchain's diagnostics.
        assert build["problemMatcher"] == problem_matcher(resolve_toolchain("gcc"))
        run = next(t for t in tasks_file["tasks"] if t["label"] == "nukebuild: run")
        assert run["args"] == ["run"]

    def test_msbuild_style_problem_matcher_for_msvc(self, tmp_path: Path):
        # The MSVC matcher is generated when an MSVC toolchain is active.
        from nukebuild.ide.vscode import _MSVC_MATCHER, problem_matcher

        fake_vs = FakeVisualStudio(tmp_path / "fake-vs")
        toolchain = fake_vs.toolchain()
        matcher = problem_matcher(toolchain)
        assert matcher == _MSVC_MATCHER
        assert matcher["pattern"]["regexp"].startswith("^(.*)\\((\\d+)\\)")

    @requires_gcc
    def test_c_cpp_properties_points_at_the_database(self, project: Path):
        from nukebuild.ide.vscode import intellisense_mode
        from nukebuild.toolchains.registry import resolve_toolchain

        assert main(["--toolchain", "gcc", "ide", "generate", "vscode"]) == 0
        properties = json.loads((project / ".vscode" / "c_cpp_properties.json").read_text())
        configuration = next(
            c for c in properties["configurations"] if c["name"] == "NukeBuild"
        )
        assert configuration["compileCommands"] == "${workspaceFolder}/.vscode/compile_commands.json"
        assert (project / ".vscode" / "compile_commands.json").is_file()
        assert configuration["intelliSenseMode"] == intellisense_mode(resolve_toolchain("gcc"))
        assert any("include" in path for path in configuration["includePath"])
        assert "CORE=1" in configuration["defines"]
        # Completeness for IntelliSense: compiler path + language standard.
        assert Path(configuration["compilerPath"]).name.lower() in {"g++", "g++.exe", "g++.cmd"}
        assert configuration["cppStandard"] == "c++20"

    def test_msvc_intellisense_gets_compiler_path_and_sdk_version(self, tmp_path: Path, monkeypatch):
        fake_vs = FakeVisualStudio(tmp_path / "fake-vs")
        root = tmp_path / "proj"
        write_project(
            root,
            """
            from nukebuild import Project

            project = Project("msvcide")
            project.executable("app", sources=["src/main.cpp"], cpp_standard="17")
            """,
            {"src/main.cpp": "int main() {}"},
        )
        monkeypatch.chdir(root)
        from nukebuild.ide.vscode import generate_c_cpp_properties

        path = generate_c_cpp_properties(
            _load(root), fake_vs.toolchain()
        )
        properties = json.loads(path.read_text())
        configuration = next(c for c in properties["configurations"] if c["name"] == "NukeBuild")
        compiler_name = Path(configuration["compilerPath"]).name.lower()
        assert compiler_name in {"cl.exe", "cl.cmd"}
        assert configuration["windowsSdkVersion"] == "10.0.22621.0"
        assert configuration["intelliSenseMode"] == "msvc-x64"
        assert configuration["cppStandard"] == "c++17"

    def test_user_configuration_is_preserved(self, project: Path):
        properties_path = project / ".vscode" / "c_cpp_properties.json"
        properties_path.parent.mkdir(parents=True)
        properties_path.write_text(
            json.dumps({"configurations": [{"name": "MyConfig", "includePath": ["${workspaceFolder}/x"]}]})
        )
        if not GCC_AVAILABLE:
            pytest.skip("g++ is not available on this platform")
        assert main(["ide", "generate", "vscode"]) == 0
        properties = json.loads(properties_path.read_text())
        names = [c["name"] for c in properties["configurations"]]
        assert "MyConfig" in names
        assert "NukeBuild" in names


def _load(root: Path):
    from nukebuild.configuration import load_config

    return load_config(root / "build.py")


class TestVisualStudioIntegration:
    @requires_gcc
    def test_generates_open_folder_configuration(self, project: Path):
        assert main(["--toolchain", "gcc", "ide", "generate", "visualstudio"]) == 0
        cpp_properties = project / "CppProperties.json"
        tasks_file = project / ".vs" / "tasks.vs.json"
        launch_file = project / ".vs" / "launch.vs.json"
        assert cpp_properties.is_file() and tasks_file.is_file() and launch_file.is_file()
        assert not (project / "nukebuild.sln").exists()
        assert not (project / "nukebuild.vcxproj").exists()

        properties = json.loads(cpp_properties.read_text())
        configuration = next(c for c in properties["configurations"] if c["name"] == "NukeBuild | Debug")
        assert configuration["intelliSenseMode"] == "linux-gcc-x64"
        assert "${workspaceRoot}/**" in configuration["includePath"]
        assert "include" in configuration["includePath"]
        assert "CORE=1" in configuration["defines"]
        assert "-std=c++20" in configuration["compilerSwitches"]
        assert any(c["name"] == "NukeBuild | Release" for c in properties["configurations"])

        tasks = json.loads(tasks_file.read_text())["tasks"]
        labels = [task["taskLabel"] for task in tasks]
        assert "NukeBuild: Build | Debug" in labels
        assert "NukeBuild: Rebuild | Release" in labels
        assert "NukeBuild: Clean" in labels
        assert "NukeBuild: Run | app | Debug" in labels
        build = next(task for task in tasks if task["taskLabel"] == "NukeBuild: Build | Debug")
        assert build["type"] == "launch"
        assert build["contextType"] == "build"
        assert build["command"] == "nukebuild"
        assert build["args"] == ["build", "--profile", "debug"]
        assert build["workingDirectory"] == "${workspaceRoot}"
        run_task = next(task for task in tasks if task["taskLabel"] == "NukeBuild: Run | app | Debug")
        expected_executable = "app.exe" if os.name == "nt" else "app"
        assert run_task["appliesTo"].endswith(f"/debug/bin/{expected_executable}")

        launch = json.loads(launch_file.read_text())
        debug = next(c for c in launch["configurations"] if c["name"] == "NukeBuild: Run | app | Debug")
        assert debug["type"] == "default"
        assert debug["project"].endswith(f"/debug/bin/{expected_executable}")
        assert debug["currentDir"] == "${workspaceRoot}"

    def test_regeneration_merges_without_duplicates(self, project: Path):
        assert main(["ide", "generate", "visualstudio"]) == 0
        tasks_file = project / ".vs" / "tasks.vs.json"
        tasks = json.loads(tasks_file.read_text())
        tasks["tasks"].append({"taskLabel": "My custom task", "appliesTo": "/", "type": "launch", "command": "echo"})
        tasks_file.write_text(json.dumps(tasks))
        assert main(["ide", "generate", "visualstudio"]) == 0
        tasks = json.loads(tasks_file.read_text())["tasks"]
        labels = [task["taskLabel"] for task in tasks]
        assert labels.count("NukeBuild: Build | Debug") == 1
        assert "My custom task" in labels

    def test_force_replaces_generated_files(self, project: Path):
        assert main(["ide", "generate", "visualstudio"]) == 0
        cpp_path = project / "CppProperties.json"
        cpp_path.write_text('{"configurations": [{"name": "UserConfig"}]}')
        assert main(["ide", "generate", "visualstudio", "--force"]) == 0
        properties = json.loads(cpp_path.read_text())
        assert [item["name"] for item in properties["configurations"]] == ["NukeBuild | Debug", "NukeBuild | Release"]

    def test_preserves_user_cpp_and_launch_configurations(self, project: Path):
        assert main(["ide", "generate", "visualstudio"]) == 0
        cpp_path = project / "CppProperties.json"
        cpp_data = json.loads(cpp_path.read_text())
        cpp_data["configurations"].append({"name": "My C++ Setup", "includePath": ["custom"]})
        cpp_path.write_text(json.dumps(cpp_data))
        launch_path = project / ".vs" / "launch.vs.json"
        launch_data = json.loads(launch_path.read_text())
        launch_data["configurations"].append({"type": "default", "project": "custom.exe", "name": "My Debugger"})
        launch_path.write_text(json.dumps(launch_data))
        assert main(["ide", "generate", "visualstudio"]) == 0
        cpp_names = [c["name"] for c in json.loads(cpp_path.read_text())["configurations"]]
        launch_names = [c["name"] for c in json.loads(launch_path.read_text())["configurations"]]
        assert "My C++ Setup" in cpp_names
        assert "My Debugger" in launch_names
        assert cpp_names.count("NukeBuild | Debug") == 1
        assert cpp_names.count("NukeBuild | Release") == 1
        assert launch_names.count("NukeBuild: Run | app | Debug") == 1

    def test_no_executable_still_generates_browsing_and_tasks(self, tmp_path: Path, monkeypatch):
        root = tmp_path / "library-only"
        write_project(
            root,
            "from nukebuild import Project\nproject = Project('library')\nproject.static_library('core', sources=['src/core.cpp'])\n",
            {"src/core.cpp": "int core() { return 1; }\n"},
        )
        monkeypatch.chdir(root)
        assert main(["ide", "generate", "visualstudio"]) == 0
        assert (root / "CppProperties.json").is_file()
        assert (root / ".vs" / "tasks.vs.json").is_file()
        assert not (root / ".vs" / "launch.vs.json").exists()

    def test_msvc_uses_native_visual_studio_intellisense_environment(self, tmp_path: Path):
        from nukebuild.ide.visualstudio import _cpp_properties
        from nukebuild.configuration import load_config

        root = tmp_path / "msvc-project"
        write_project(root, IDE_CONFIG, IDE_FILES)
        model = load_config(root / "build.py")
        toolchain = FakeVisualStudio(tmp_path / "fake-vs").toolchain()
        data = _cpp_properties(model, toolchain)
        configuration = data["configurations"][0]
        assert configuration["intelliSenseMode"] == "windows-msvc-x64"
        assert configuration["inheritEnvironments"] == ["msvc_x64"]
        assert "/std:c++20" in configuration["compilerSwitches"]

    def test_unparseable_existing_file_is_refused(self, project: Path, capsys):
        assert main(["ide", "generate", "visualstudio"]) == 0
        tasks_file = project / ".vs" / "tasks.vs.json"
        tasks_file.write_text("{not json")
        assert main(["ide", "generate", "visualstudio"]) == 1
        assert "cannot parse" in capsys.readouterr().err
        assert tasks_file.read_text() == "{not json"


class TestIntegrationsShareOneEngine:
    def test_every_task_invokes_the_same_cli(self, project: Path):
        assert main(["ide", "generate", "zed"]) == 0
        zed = json.loads((project / ".zed" / "tasks.json").read_text())
        for task in zed:
            if task["label"].startswith("nukebuild: "):
                assert task["command"] == "nukebuild"  # one engine, no exceptions

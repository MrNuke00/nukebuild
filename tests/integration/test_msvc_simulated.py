"""Complete simulated-MSVC builds: stub cl/lib/link over a fake VS layout.

These tests run the *entire* pipeline — vswhere discovery, INCLUDE/LIB
environment construction, compile with /sourceDependencies, archive, link
(with import libraries for shared libraries), and incremental state —
against faithful stub tools. These tests complement the separate
real-Windows integration test, which exercises MSVC discovery, a real build,
executable execution, and incremental no-op behavior.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from nukebuild.configuration import load_config
from nukebuild.diagnostics.errors import CompileError
from nukebuild.diagnostics.reporting import Console
from nukebuild.executor.runner import BuildRunner
from nukebuild.incremental.state import BuildState
from nukebuild.model.layout import OutputLayout
from nukebuild.planner.plan import BuildPlanner
from tests.conftest import write_project
from tests.msvc_fakes import FakeVisualStudio

SIM_CONFIG = """
    from nukebuild import Project

    project = Project("sim")

    project.static_library("core", sources=["src/core.cpp"], include_dirs=["include"])
    project.executable("app", sources=["src/main.cpp"], depends=["core"])
"""

SIM_FILES = {
    "include/core.h": "#pragma once\nint core_value();\n",
    "src/core.cpp": '#include "core.h"\nint core_value() { return 7; }\n',
    "src/main.cpp": '#include "core.h"\nint core() { return core_value(); }\n',
}

SHARED_CONFIG = """
    from nukebuild import Project

    project = Project("simshared")

    project.shared_library("plugin", sources=["src/plugin.cpp"])
    project.executable("app", sources=["src/main.cpp"], depends=["plugin"])
"""

SHARED_FILES = {
    "src/plugin.cpp": 'extern "C" int the_answer() { return 42; }\n',
    "src/main.cpp": "extern \"C\" int the_answer();\nint main() { return the_answer(); }\n",
}


@pytest.fixture(scope="module")
def fake_vs(tmp_path_factory) -> FakeVisualStudio:
    return FakeVisualStudio(tmp_path_factory.mktemp("fake-vs"))


class SimBuild:
    """Drives the engine directly with a simulated MSVC toolchain."""

    def __init__(self, project_root: Path, toolchain) -> None:
        self.model = load_config(project_root / "build.py")
        self.toolchain = toolchain
        self.layout = OutputLayout(self.model.root, self.model.build_dir)

    def run(self, *, console: Console | None = None, force: bool = False):
        plan = BuildPlanner(self.model, self.toolchain).plan()
        state = BuildState.load(self.layout.state_file)
        runner = BuildRunner(console or Console(no_color=True))
        return runner.run(plan, state, force=force)


@pytest.fixture
def sim_project(tmp_path: Path, fake_vs: FakeVisualStudio) -> SimBuild:
    write_project(tmp_path / "sim", SIM_CONFIG, SIM_FILES)
    return SimBuild(tmp_path / "sim", fake_vs.toolchain())


class TestSimulatedMsvcPipeline:
    def test_full_build_produces_all_artifacts(self, sim_project: SimBuild, capsys):
        summary = sim_project.run()
        assert summary.executed == 4  # compile core, archive core, compile main, link app
        managed = sim_project.layout.managed_root / "msvc" / "debug"
        assert (managed / "obj" / "core" / "src_core.cpp.obj").is_file()
        assert (managed / "lib" / "core.lib").is_file()
        assert (managed / "bin" / "app.exe").is_file()
        output = capsys.readouterr().out
        assert "[1/4] C++ src/core.cpp" in output
        assert "[4/4] app" in output

    def test_second_build_is_a_noop(self, sim_project: SimBuild):
        assert sim_project.run().executed == 4
        assert sim_project.run().executed == 0  # /sourceDependencies deps tracked

    def test_source_change_rebuilds_unit_and_link(self, sim_project: SimBuild):
        assert sim_project.run().executed == 4
        (sim_project.model.root / "src" / "main.cpp").write_text(
            '#include "core.h"\nint core() { return core_value() + 1; }\n'
        )
        assert sim_project.run().executed == 2  # main TU + app link

    def test_compile_failure_reports_msvc_style_error(
        self, tmp_path: Path, fake_vs: FakeVisualStudio, capsys
    ):
        write_project(
            tmp_path / "fail",
            SIM_CONFIG,
            {**SIM_FILES, "src/main.cpp": '#include "core.h"\n#error simulated failure\n'},
        )
        build = SimBuild(tmp_path / "fail", fake_vs.toolchain())
        with pytest.raises(CompileError) as excinfo:
            build.run()
        assert excinfo.value.exit_code == 2
        assert "C1189" in excinfo.value.output
        output = capsys.readouterr().out
        assert "fatal error C1189" in output  # raw MSVC-style output preserved

    def test_response_files_deliver_arguments(self, tmp_path: Path, fake_vs: FakeVisualStudio):
        write_project(tmp_path / "rsp", SIM_CONFIG, SIM_FILES)
        build = SimBuild(tmp_path / "rsp", fake_vs.toolchain(response_threshold=10))
        summary = build.run()
        assert summary.executed == 4
        assert (build.layout.managed_root / "msvc" / "debug" / "bin" / "app.exe").is_file()

    def test_shared_library_uses_an_import_library(
        self, tmp_path: Path, fake_vs: FakeVisualStudio
    ):
        write_project(tmp_path / "shared", SHARED_CONFIG, SHARED_FILES)
        build = SimBuild(tmp_path / "shared", fake_vs.toolchain())
        assert build.run().executed == 4  # plugin TU, plugin link, app TU, app link
        managed = build.layout.managed_root / "msvc" / "debug"
        assert (managed / "bin" / "plugin.dll").is_file()
        import_library = managed / "lib" / "plugin.lib"
        assert import_library.is_file()  # /IMPLIB produced it
        # The executable linked against the import library, not the DLL.
        plan = BuildPlanner(build.model, build.toolchain).plan()
        app_link = [action for action in plan.link_actions if action.target == "app"][0]
        assert str(import_library) in app_link.command
        assert str(managed / "bin" / "plugin.dll") not in app_link.command

    def test_missing_import_library_forces_link_and_recreates_its_directory(
        self, tmp_path: Path, fake_vs: FakeVisualStudio
    ):
        write_project(tmp_path / "shared", SHARED_CONFIG, SHARED_FILES)
        build = SimBuild(tmp_path / "shared", fake_vs.toolchain())
        build.run()
        import_library = build.layout.managed_root / "msvc" / "debug" / "lib" / "plugin.lib"
        import_library.unlink()
        import_library.parent.rmdir()

        summary = build.run()
        assert summary.executed == 1  # only the plugin link needs to run again
        assert import_library.is_file()

"""Unit tests for MSVC discovery and command generation.

Discovery is exercised against a synthetic Visual Studio layout with stub
``vswhere.exe`` (see ``tests/msvc_fakes.py``); invocation is exercised
against a recording stub ``cl.exe``. This is the *simulated* part of the
MSVC support level (see docs/architecture.md, support matrix) — real-Windows
validation is a roadmap item.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from nukebuild.diagnostics.errors import ToolchainError
from nukebuild.model.target import TargetKind
from nukebuild.planner.settings import ArchiveSettings, CompileSettings, LinkSettings
from nukebuild.toolchains.base import DependencyCaptureStyle
from nukebuild.toolchains.msvc import MsvcLocator, MsvcToolchain
from tests.conftest import write_stub
from tests.msvc_fakes import FakeVisualStudio


@pytest.fixture(scope="module")
def fake_vs(tmp_path_factory) -> FakeVisualStudio:
    return FakeVisualStudio(tmp_path_factory.mktemp("fake-vs"))




@pytest.fixture
def toolchain(fake_vs: FakeVisualStudio) -> MsvcToolchain:
    locator = fake_vs.locator
    return MsvcToolchain(locator.locate(), locator.find_windows_sdk())


def debug_settings() -> CompileSettings:
    return CompileSettings(
        target="app",
        profile="debug",
        source=Path("/proj/src/main.cpp"),
        include_dirs=(Path("/proj/include"),),
        defines=("FOO=1", "BAR"),
        cpp_standard="20",
        optimization="none",
        debug_info=True,
        debug_runtime=True,
    )


class TestDiscovery:
    def test_vswhere_finds_newest_toolset(self, fake_vs: FakeVisualStudio):
        installation = fake_vs.locator.locate()
        assert installation.toolset_version == "14.40.33811"
        assert installation.display_name == "Visual Studio Community 2022"
        assert installation.cl_path.is_file()
        assert installation.arch == "x64"

    def test_all_installations_are_reported(self, fake_vs: FakeVisualStudio):
        installations = fake_vs.locator.find_installations()
        assert sorted(item.toolset_version for item in installations) == [
            "14.29.30133",
            "14.40.33811",
        ]

    def test_missing_vswhere_is_a_clear_error(self, tmp_path: Path):
        locator = MsvcLocator(
            program_files=tmp_path / "pf", windows_kits_root=tmp_path / "kits"
        )
        with pytest.raises(ToolchainError) as excinfo:
            locator.locate()
        message = str(excinfo.value)
        assert "vswhere.exe not found" in message
        assert "Desktop development with C++" in message

    def test_no_toolset_found(self, tmp_path: Path):
        vswhere = write_stub(tmp_path, "vswhere", "import json\nprint(json.dumps([]))\n")
        locator = MsvcLocator(
            program_files=tmp_path / "pf",
            windows_kits_root=tmp_path / "kits",
            vswhere_path=vswhere,
        )
        with pytest.raises(ToolchainError, match="no MSVC toolset found"):
            locator.locate()

    def test_developer_prompt_environment_is_respected(self, fake_vs: FakeVisualStudio, monkeypatch):
        tools_dir = (
            fake_vs.installs_root / "vs2022" / "VC" / "Tools" / "MSVC" / "14.40.33811"
        )
        monkeypatch.setenv("VCToolsInstallDir", str(tools_dir))
        installation = MsvcLocator().locate()
        assert installation.toolset_version == "14.40.33811"
        assert installation.display_name == "Developer Prompt environment"
        assert installation.arch == "x64"

    def test_developer_prompt_uses_exact_active_toolset(self, tmp_path: Path, monkeypatch):
        fake_vs = FakeVisualStudio(tmp_path / "fake-vs")
        older_tools = fake_vs.installs_root / "vs2022" / "VC" / "Tools" / "MSVC" / "14.30.30000"
        bin_dir = older_tools / "bin" / "Hostx64" / "x64"
        bin_dir.mkdir(parents=True, exist_ok=True)
        for name in ("cl.exe", "link.exe", "lib.exe"):
            (bin_dir / name).write_text("stub", encoding="utf-8")
        (older_tools / "include").mkdir(exist_ok=True)
        (older_tools / "lib" / "x64").mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("VCToolsInstallDir", str(older_tools))
        installation = fake_vs.locator.locate()
        assert installation.toolset_version == "14.30.30000"
        assert installation.vc_tools_dir == older_tools

    def test_incomplete_latest_toolset_falls_back_to_older_valid_toolset(self, tmp_path: Path):
        fake_vs = FakeVisualStudio(tmp_path / "fake-vs")
        tools_root = fake_vs.installs_root / "vs2022" / "VC" / "Tools" / "MSVC"
        older_tools = tools_root / "14.30.30000"
        bin_dir = older_tools / "bin" / "Hostx64" / "x64"
        bin_dir.mkdir(parents=True, exist_ok=True)
        for name in ("cl.exe", "link.exe", "lib.exe"):
            (bin_dir / name).write_text("stub", encoding="utf-8")
        (older_tools / "include").mkdir(exist_ok=True)
        (older_tools / "lib" / "x64").mkdir(parents=True, exist_ok=True)
        (tools_root / "14.40.33811" / "bin" / "Hostx64" / "x64" / "link.exe").unlink()
        installation = next(
            item for item in fake_vs.locator.find_installations()
            if item.installation_path.name == "vs2022"
        )
        assert installation.toolset_version == "14.30.30000"


class TestArchitecture:
    """MsvcInstallation.arch and the Developer Prompt arch-mismatch guard.

    NukeBuild only generates x64 MSVC commands today (see MsvcInstallation's
    docstring) — these tests cover the honest reporting of that fact and the
    fail-fast guard against silently using the wrong toolset, not full
    non-x64 build support.
    """

    def test_matching_target_arch_is_unaffected(
        self, fake_vs: FakeVisualStudio, monkeypatch
    ):
        tools_dir = (
            fake_vs.installs_root / "vs2022" / "VC" / "Tools" / "MSVC" / "14.40.33811"
        )
        monkeypatch.setenv("VCToolsInstallDir", str(tools_dir))
        monkeypatch.setenv("VSCMD_ARG_TGT_ARCH", "x64")
        installation = MsvcLocator().locate()
        assert installation.arch == "x64"

    def test_mismatched_target_arch_is_a_clear_error(
        self, fake_vs: FakeVisualStudio, monkeypatch
    ):
        tools_dir = (
            fake_vs.installs_root / "vs2022" / "VC" / "Tools" / "MSVC" / "14.40.33811"
        )
        monkeypatch.setenv("VCToolsInstallDir", str(tools_dir))
        monkeypatch.setenv("VSCMD_ARG_TGT_ARCH", "x86")
        with pytest.raises(ToolchainError) as excinfo:
            MsvcLocator().locate()
        message = str(excinfo.value)
        assert "x86" in message
        assert "x64" in message

    def test_absent_target_arch_variable_is_unaffected(
        self, fake_vs: FakeVisualStudio, monkeypatch
    ):
        tools_dir = (
            fake_vs.installs_root / "vs2022" / "VC" / "Tools" / "MSVC" / "14.40.33811"
        )
        monkeypatch.setenv("VCToolsInstallDir", str(tools_dir))
        monkeypatch.delenv("VSCMD_ARG_TGT_ARCH", raising=False)
        installation = MsvcLocator().locate()
        assert installation.toolset_version == "14.40.33811"

    def test_windows_sdk_newest_version(self, fake_vs: FakeVisualStudio):
        sdk = fake_vs.locator.find_windows_sdk()
        assert sdk.version == "10.0.22621.0"
        assert "ucrt" in [part.name for part in sdk.include_dirs]

    def test_missing_windows_sdk_is_a_clear_error(self, tmp_path: Path):
        locator = MsvcLocator(program_files=tmp_path / "pf", windows_kits_root=tmp_path / "kits")
        with pytest.raises(ToolchainError) as excinfo:
            locator.find_windows_sdk()
        assert "no complete Windows 10/11 SDK found" in str(excinfo.value)

    def test_incomplete_newer_sdk_is_skipped(self, fake_vs: FakeVisualStudio):
        incomplete = fake_vs.kits_root / "Include" / "10.0.99999.0"
        (incomplete / "ucrt").mkdir(parents=True)
        sdk = fake_vs.locator.find_windows_sdk()
        assert sdk.version == "10.0.22621.0"

    def test_vswhere_non_list_json_is_a_clear_error(self, tmp_path: Path):
        vswhere = write_stub(tmp_path, "vswhere", "print('\"unexpected\"')\n")
        locator = MsvcLocator(
            program_files=tmp_path / "pf",
            windows_kits_root=tmp_path / "kits",
            vswhere_path=vswhere,
        )
        with pytest.raises(ToolchainError, match="expected a list"):
            locator.find_installations()


class TestCommands:
    def test_debug_compile_command(self, toolchain: MsvcToolchain):
        output = Path("/proj/Build/main.obj")
        command = toolchain.compile_command(debug_settings(), output)
        argv = command.argv
        assert argv[0] == str(toolchain._installation.cl_path)
        for flag in ("/nologo", "/c", "/EHsc", "/Od", "/Zi", "/FS", "/MDd", "/std:c++20"):
            assert flag in argv
        index = argv.index("/D")
        assert argv[index + 1] == "FOO=1"
        index = argv.index("/I")
        assert argv[index + 1] == str(Path("/proj/include"))
        # /Fo must be directly concatenated to its path — a separate token
        # is parsed by real cl.exe as an extra, unrelated source file
        # (warning D9027) and silently ignored. Regression test for that.
        assert f"/Fo{output}" in argv
        assert "/Fo" not in argv  # must never appear as its own bare token
        assert argv[-1] == str(Path("/proj/src/main.cpp"))
        index = argv.index("/sourceDependencies")
        assert argv[index + 1].endswith("main.obj.deps.json")

    def test_release_compile_command(self, toolchain: MsvcToolchain):
        settings = CompileSettings(
            target="app",
            profile="release",
            source=Path("/proj/src/main.cpp"),
            optimization="speed",
            debug_info=False,
            debug_runtime=False,
        )
        command = toolchain.compile_command(settings, Path("/proj/Build/main.obj"))
        argv = command.argv
        assert "/O2" in argv
        assert "/MD" in argv
        assert "/Zi" not in argv
        assert "/MDd" not in argv

    def test_size_optimization(self, toolchain: MsvcToolchain):
        settings = CompileSettings(
            target="app", profile="release", source=Path("/x/a.cpp"), optimization="size"
        )
        argv = toolchain.compile_command(settings, Path("/x/a.obj")).argv
        assert "/O1" in argv

    def test_link_command(self, toolchain: MsvcToolchain):
        settings = LinkSettings(
            target="app",
            profile="debug",
            kind=TargetKind.EXECUTABLE,
            objects=(Path("/o/a.obj"), Path("/o/b.obj")),
            libraries=(Path("/o/core.lib"),),
            link_options=("/OPT:REF",),
            debug_info=True,
        )
        argv = toolchain.link_command(settings, Path("/o/app.exe"))
        assert argv[0] == str(toolchain._installation.linker_path)
        for expected in ("/NOLOGO", "/DEBUG", "/SUBSYSTEM:CONSOLE", "/MACHINE:X64"):
            assert expected in argv
        assert str(Path("/o/a.obj")) in argv
        assert str(Path("/o/b.obj")) in argv
        assert str(Path("/o/core.lib")) in argv
        assert "kernel32.lib" in argv
        assert "/OPT:REF" in argv
        assert f"/OUT:{Path('/o/app.exe')}" in argv

    def test_shared_library_link_command(self, toolchain: MsvcToolchain):
        settings = LinkSettings(
            target="plugin",
            profile="release",
            kind=TargetKind.SHARED_LIBRARY,
            objects=(Path("/o/p.obj"),),
            debug_info=False,
            import_library=Path("/o/plugin.lib"),
        )
        argv = toolchain.link_command(settings, Path("/o/plugin.dll"))
        assert "/DLL" in argv
        assert f"/IMPLIB:{Path('/o/plugin.lib')}" in argv
        assert "/DEBUG" not in argv

    def test_archive_command(self, toolchain: MsvcToolchain):
        settings = ArchiveSettings(
            target="core", profile="debug", objects=(Path("/o/a.obj"),)
        )
        argv = toolchain.archive_command(settings, Path("/o/core.lib"))
        assert argv[0] == str(toolchain._installation.librarian_path)
        assert "/NOLOGO" in argv
        assert f"/OUT:{Path('/o/core.lib')}" in argv
        assert str(Path("/o/a.obj")) in argv

    def test_object_output_path_is_concatenated_not_a_separate_token(
        self, toolchain: MsvcToolchain
    ):
        """Regression test for a real-Windows-discovered defect: cl.exe
        requires /Fo<path> concatenated with no space. A separate ["/Fo",
        path] token pair is parsed by real cl.exe as an unrelated extra
        source file (warning D9027) and silently ignored — the requested
        object path is never honored. This was not caught by the simulated
        fixture suite because tests/msvc_fakes.py's stub cl.exe originally
        shared the same wrong assumption; both have been fixed together.
        """
        output = Path("/proj/Build/sub/main.obj")
        argv = toolchain.compile_command(debug_settings(), output).argv
        assert f"/Fo{output}" in argv
        assert "/Fo" not in argv
        # The object path must never appear as its own, separate argv entry.
        assert str(output) not in argv

    def test_dependency_capture_style(self, toolchain: MsvcToolchain):
        capture = toolchain.dependency_capture(debug_settings(), Path("/p/main.obj"))
        assert capture.style is DependencyCaptureStyle.SOURCE_DEPENDENCIES
        assert capture.path is not None and capture.path.name == "main.obj.deps.json"


class TestResponseFiles:
    def test_long_commands_use_response_files(self, fake_vs: FakeVisualStudio):
        locator = fake_vs.locator
        chained = MsvcToolchain(locator.locate(), locator.find_windows_sdk(), response_threshold=10)
        output = Path("/proj/Build/main.obj")
        command = chained.compile_command(debug_settings(), output)
        assert command.argv[1].startswith("@")
        assert command.argv[-1] == str(Path("/proj/src/main.cpp"))
        assert len(command.response_files) == 1
        response = command.response_files[0]
        assert response.path.name == "main.obj.rsp"
        assert "/EHsc" in response.arguments
        # The expanded command contains every real argument
        expanded = command.expanded_argv
        assert expanded[0] == command.argv[0]
        assert expanded[-1] == str(Path("/proj/src/main.cpp"))
        assert "/EHsc" in expanded
        assert f"/Fo{output}" in expanded

    def test_short_commands_stay_on_the_command_line(self, toolchain: MsvcToolchain):
        command = toolchain.compile_command(debug_settings(), Path("/p/main.obj"))
        assert command.response_files == ()
        assert command.argv == command.expanded_argv


class TestCapabilities:
    def test_compiler_executable_is_the_located_cl(self, toolchain: MsvcToolchain):
        assert toolchain.compiler_executable == toolchain._installation.cl_path

    def test_system_include_dirs_match_the_environment(self, toolchain: MsvcToolchain):
        system_dirs = toolchain.system_include_dirs()
        include_entries = toolchain.environment()["INCLUDE"].split(os.pathsep)
        assert str(system_dirs[0]) in include_entries
        assert any("ucrt" in str(part) for part in system_dirs)
        assert toolchain.windows_sdk_version == "10.0.22621.0"

    def test_environment_and_validation(self, toolchain: MsvcToolchain):
        environment = toolchain.environment()
        lib = environment["LIB"].split(os.pathsep)
        assert any(part.endswith("x64") for part in lib)
        assert environment["PATH"].startswith(str(toolchain._installation.bin_dir))
        assert environment["VCToolsInstallDir"].rstrip(os.sep) == str(toolchain._installation.vc_tools_dir)
        assert environment["WindowsSDKVersion"].rstrip(os.sep) == toolchain.windows_sdk_version
        assert environment["UniversalCRTSdkDir"].rstrip(os.sep) == str(toolchain.windows_sdk.include_root.parent.parent)
        toolchain.validate()

    def test_validate_reports_missing_tool(self, fake_vs: FakeVisualStudio):
        installation = fake_vs.locator.locate()
        installation = type(installation)(
            installation_path=installation.installation_path,
            display_name=installation.display_name,
            vc_tools_dir=installation.vc_tools_dir,
            toolset_version=installation.toolset_version,
            cl_path=Path("/missing/cl.exe"),
            linker_path=installation.linker_path,
            librarian_path=installation.librarian_path,
        )
        broken = MsvcToolchain(installation, fake_vs.locator.find_windows_sdk())
        with pytest.raises(ToolchainError, match="MSVC tool not found"):
            broken.validate()


class TestInvocation:
    def test_locate_and_invoke_the_stub_compiler(self, fake_vs: FakeVisualStudio, tmp_path: Path):
        """Locate (simulated) then actually invoke: the stub cl records its
        argv and the constructed INCLUDE environment."""
        source = tmp_path / "main.cpp"
        source.write_text("int main() { return 0; }\n")
        output = tmp_path / "main.obj"
        settings = CompileSettings(
            target="app", profile="debug", source=source, optimization="none"
        )
        locator = fake_vs.locator
        toolchain = fake_vs.toolchain()
        command = toolchain.compile_command(settings, output)

        recorded = tmp_path / "cl-invocation.json"
        environment = dict(os.environ)
        environment.update(toolchain.environment())
        environment["CL_STUB_OUTPUT"] = str(recorded)

        from nukebuild.executor.process import subprocess_run

        completed = subprocess_run(
            list(command.argv), env=environment, capture_output=True, text=True, timeout=30
        )
        assert completed.returncode == 0, completed.stderr
        assert output.is_file()
        data = json.loads(recorded.read_text())
        assert f"/Fo{output}" in data["argv"]
        assert "ucrt" in data["include"]
        assert "Microsoft (R) C/C++ Optimizing Compiler" in completed.stdout

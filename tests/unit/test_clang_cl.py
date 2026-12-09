"""Unit tests for clang-cl (implemented, not yet validated on a real install)."""

from __future__ import annotations

from pathlib import Path

import pytest

from nukebuild.diagnostics.errors import ToolchainError
from nukebuild.model.target import TargetKind
from nukebuild.model.toolchain import ToolchainId
from nukebuild.planner.settings import ArchiveSettings, CompileSettings, LinkSettings
from nukebuild.toolchains.base import DependencyCaptureStyle
from nukebuild.toolchains.clang_cl import ClangClToolchain
from tests.conftest import write_stub


@pytest.fixture
def clang_cl(tmp_path: Path) -> ClangClToolchain:
    compiler = write_stub(tmp_path, "clang-cl", "#!/usr/bin/env python3\nprint('Ubuntu clang version 17.0.6')\n")
    write_stub(tmp_path, "llvm-lib", "#!/usr/bin/env python3\nraise SystemExit(0)\n")
    return ClangClToolchain(compiler_path=compiler)


def settings(**overrides) -> CompileSettings:
    values = dict(
        target="app",
        profile="debug",
        source=Path("/proj/src/main.cpp"),
        include_dirs=(Path("/proj/include"),),
        defines=("FOO=1",),
        cpp_standard="17",
        optimization="none",
        debug_info=True,
    )
    values.update(overrides)
    return CompileSettings(**values)


class TestIdentification:
    def test_identifier_and_version(self, clang_cl: ClangClToolchain):
        assert clang_cl.identifier is ToolchainId.CLANG_CL
        assert clang_cl.version_string == "17.0.6"
        assert clang_cl.description.startswith("clang-cl 17.0.6")

    def test_suffixes_match_msvc(self, clang_cl: ClangClToolchain):
        assert clang_cl.object_suffix == ".obj"
        assert clang_cl.executable_suffix == ".exe"
        assert clang_cl.static_library_suffix == ".lib"
        assert clang_cl.shared_library_suffix == ".dll"
        assert clang_cl.import_library_suffix == ".lib"

    def test_missing_compiler_is_a_clear_error(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr("nukebuild.toolchains.discovery.shutil.which", lambda _: None)
        monkeypatch.setenv("LLVMInstallDir", "")
        monkeypatch.setenv("PATH", "")

        with pytest.raises(ToolchainError, match="clang-cl' not found"):
            ClangClToolchain()


class TestCapabilities:
    def test_compiler_executable(self, clang_cl: ClangClToolchain):
        assert clang_cl.compiler_executable == clang_cl._compiler


class TestCommands:
    def test_compile_command_uses_msvc_style_flags(self, clang_cl: ClangClToolchain):
        command = clang_cl.compile_command(settings(), Path("/out/main.obj"))
        argv = command.argv
        compiler_name = Path(argv[0]).name.lower()
        assert compiler_name in {"clang-cl", "clang-cl.cmd"}
        assert "/c" in argv and "/EHsc" in argv
        assert "/Od" in argv and "/Z7" in argv  # debug intent
        assert "/std:c++17" in argv
        assert "/D" in argv and "FOO=1" in argv
        assert "/I" in argv and str(Path("/proj/include")) in argv
        assert "/showIncludes" in argv  # stable (not localized) for clang-cl
        # /Fo must be directly concatenated — see MsvcToolchain.compile_command.
        assert f"/Fo{Path('/out/main.obj')}" in argv
        assert "/Fo" not in argv  # must never appear as its own bare token
        assert argv[-1] == str(Path("/proj/src/main.cpp"))

    def test_object_output_path_is_concatenated_not_a_separate_token(
        self, clang_cl: ClangClToolchain
    ):
        """Same regression as MsvcToolchain: /Fo requires its path directly
        concatenated. clang-cl emulates MSVC's command-line syntax, so the
        identical defect existed here too (see test_msvc.py for the
        real-Windows discovery that found this bug)."""
        output = Path("/out/sub/main.obj")
        argv = clang_cl.compile_command(settings(), output).argv
        assert f"/Fo{output}" in argv
        assert "/Fo" not in argv
        assert str(output) not in argv

    def test_link_command_forwards_to_the_linker(self, clang_cl: ClangClToolchain):
        command = clang_cl.link_command(
            LinkSettings(
                target="app",
                profile="debug",
                kind=TargetKind.EXECUTABLE,
                objects=(Path("/o/a.obj"),),
                libraries=(Path("/o/core.lib"),),
                debug_info=True,
            ),
            Path("/o/app.exe"),
        )
        argv = command
        assert str(Path("/o/a.obj")) in argv and str(Path("/o/core.lib")) in argv
        assert argv.index("/link") < argv.index("/SUBSYSTEM:CONSOLE")
        assert "/DEBUG" in argv
        assert any(str(part).startswith("/Fe") for part in argv)

    def test_shared_library_link(self, clang_cl: ClangClToolchain):
        command = clang_cl.link_command(
            LinkSettings(
                target="plug",
                profile="release",
                kind=TargetKind.SHARED_LIBRARY,
                objects=(Path("/o/p.obj"),),
                debug_info=False,
            ),
            Path("/o/plug.dll"),
        )
        assert "/DEBUG" not in command

    def test_dependency_capture_is_show_includes(self, clang_cl: ClangClToolchain):
        capture = clang_cl.dependency_capture(settings(), Path("/out/main.obj"))
        assert capture.style is DependencyCaptureStyle.SHOW_INCLUDES

    def test_archive_command_uses_llvm_lib(self, clang_cl: ClangClToolchain):
        sibling = clang_cl._compiler.parent / "llvm-lib"
        sibling.write_text("#!/usr/bin/env python3\n")
        command = clang_cl.archive_command(
            ArchiveSettings(target="core", profile="debug", objects=(Path("/o/a.obj"),)),
            Path("/o/core.lib"),
        )
        assert command[0].endswith("llvm-lib")
        assert f"/OUT:{Path('/o/core.lib')}" in command


class TestEnvironment:
    def test_without_msvc_environment_still_works(self, clang_cl: ClangClToolchain):
        # Documented behavior: with a discoverable MSVC installation the
        # environment mirrors it (INCLUDE/LIB/PATH); without one, clang-cl
        # falls back to {} and still validates (its bundled headers suffice).
        # Both branches are real environments — a Windows machine with Visual
        # Studio installed must exercise the first, not skip the test.
        from nukebuild.toolchains.msvc import MsvcLocator

        try:
            MsvcLocator().locate()
            msvc_available = True
        except ToolchainError:
            msvc_available = False
        environment = clang_cl.environment()
        if msvc_available:
            assert "INCLUDE" in environment and "LIB" in environment
            assert "PATH" in environment
        else:
            assert environment == {}
        if __import__("os").name == "nt" and not msvc_available:
            with pytest.raises(ToolchainError, match="MSVC/Windows SDK environment"):
                clang_cl.validate()
        else:
            clang_cl.validate()


class TestDiscovery:
    def test_explicit_compiler_path_must_exist(self, tmp_path: Path):
        with pytest.raises(ToolchainError, match="compiler not found"):
            ClangClToolchain(compiler_path=tmp_path / "missing-clang-cl")

    def test_llvm_librarian_exe_sibling_is_found(self, tmp_path: Path):
        compiler = write_stub(tmp_path, "clang-cl.exe", "#!/usr/bin/env python3\nprint('clang version 18.1.0')\n")
        librarian = tmp_path / "llvm-lib.exe"
        librarian.write_text("stub", encoding="utf-8")
        toolchain = ClangClToolchain(compiler_path=compiler)
        assert toolchain._find_librarian() == librarian

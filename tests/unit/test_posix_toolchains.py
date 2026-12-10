"""Unit tests for the GCC and Clang (POSIX-style) toolchain adapters."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from nukebuild.diagnostics.errors import ToolchainError
from nukebuild.model.target import TargetKind
from nukebuild.model.toolchain import ToolchainId
from nukebuild.planner.settings import ArchiveSettings, CompileSettings, LinkSettings
from nukebuild.toolchains.base import DependencyCaptureStyle
from nukebuild.toolchains.posix import (
    ClangToolchain,
    GccToolchain,
    parse_system_include_report,
)
from tests.conftest import write_stub

SYSTEM_INCLUDE_REPORT = """\
ignoring nonexistent directory "x"
#include <...> search starts here:
 /usr/include/c++/12
 /usr/include/x86_64-linux-gnu/c++/12
 /usr/include
End of search list.
# 1 "<stdin>"
"""

DRIVER_STUB = """#!/usr/bin/env python3
import sys
if "-v" in sys.argv:
    sys.stderr.write(%(report)r)
    sys.exit(0)
print(%(banner)r)
""" % {
    "report": SYSTEM_INCLUDE_REPORT,
    "banner": "stub-g++ (test) 11.4.0",
}


@pytest.fixture
def fake_gxx(tmp_path: Path) -> Path:
    return write_stub(tmp_path, "g++", DRIVER_STUB)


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
        debug_runtime=True,
    )
    values.update(overrides)
    return CompileSettings(**values)


class TestGccCommands:
    def test_compile_command(self, fake_gxx: Path):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        command = toolchain.compile_command(settings(), Path("/out/main.o"))
        argv = command.argv
        assert argv[:5] == (
            str(fake_gxx),
            "-c",
            str(Path("/proj/src/main.cpp")),
            "-o",
            str(Path("/out/main.o")),
        )
        assert "-O0" in argv
        assert "-g" in argv
        assert "-std=c++17" in argv
        index = argv.index("-I")
        assert argv[index + 1] == str(Path("/proj/include"))
        assert "-DFOO=1" in argv
        assert "-MMD" in argv
        index = argv.index("-MF")
        assert argv[index + 1].endswith("main.o.d")

    def test_release_compile_command(self, fake_gxx: Path):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        argv = toolchain.compile_command(
            settings(profile="release", optimization="speed", debug_info=False, debug_runtime=False),
            Path("/out/main.o"),
        ).argv
        assert "-O2" in argv
        assert "-g" not in argv
        # debug_runtime has no GCC equivalent and is deliberately ignored
        assert not [part for part in argv if "MDd" in part or "debug" in part]

    def test_size_optimization(self, fake_gxx: Path):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        argv = toolchain.compile_command(settings(optimization="size"), Path("/out/m.o")).argv
        assert "-Os" in argv

    def test_archive_command(self, fake_gxx: Path, monkeypatch):
        # The command is inspected, not executed; create the exact
        # companion filename expected by _find_companion().
        (fake_gxx.parent / "ar").write_text("", encoding="utf-8")
        # Do not let a globally installed gcc-ar.exe outrank this test's local stub.
        monkeypatch.setattr("nukebuild.toolchains.posix.shutil.which", lambda _name: None)
        toolchain = GccToolchain(compiler_path=fake_gxx)
        command = toolchain.archive_command(
            ArchiveSettings(target="core", profile="debug", objects=(Path("/o/a.o"),)),
            Path("/o/core.a"),
        )
        archiver_name = Path(command[0]).name.lower()
        assert archiver_name in {"ar", "ar.cmd", "ar.exe", "gcc-ar", "gcc-ar.cmd", "gcc-ar.exe"}
        assert command[1:4] == ("rcs", str(Path("/o/core.a")), str(Path("/o/a.o")))

    def test_link_command(self, fake_gxx: Path):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        command = toolchain.link_command(
            LinkSettings(
                target="app",
                profile="debug",
                kind=TargetKind.EXECUTABLE,
                objects=(Path("/o/a.o"), Path("/o/b.o")),
                libraries=(Path("/o/core.a"),),
                link_options=("-Wl,--as-needed",),
            ),
            Path("/o/app"),
        )
        assert command[0] == str(fake_gxx)
        assert command[1:3] == ("-o", str(Path("/o/app")))
        assert str(Path("/o/a.o")) in command
        assert str(Path("/o/b.o")) in command
        assert str(Path("/o/core.a")) in command
        assert "-Wl,--as-needed" in command

    def test_shared_link_command(self, fake_gxx: Path):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        command = toolchain.link_command(
            LinkSettings(target="plug", profile="debug", kind=TargetKind.SHARED_LIBRARY, objects=(Path("/o/p.o"),)),
            Path("/o/plug.so"),
        )
        assert "-shared" in command

    def test_mingw_shared_link_emits_import_library(self, fake_gxx: Path, monkeypatch):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        monkeypatch.setattr(
            toolchain, "_query_driver_value",
            lambda option: "x86_64-w64-mingw32" if option == "-dumpmachine" else "",
        )
        import_library = Path("/out/lib/plug.dll.a")
        command = toolchain.link_command(
            LinkSettings(
                target="plug", profile="debug", kind=TargetKind.SHARED_LIBRARY,
                objects=(Path("/o/p.o"),), import_library=import_library,
            ),
            Path("/out/bin/plug.dll"),
        )
        assert "-shared" in command
        assert f"-Wl,--out-implib,{import_library}" in command

    def test_dependency_capture(self, fake_gxx: Path):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        capture = toolchain.dependency_capture(settings(), Path("/out/main.o"))
        assert capture.style is DependencyCaptureStyle.DEPFILE
        assert capture.path is not None and capture.path.name == "main.o.d"


class TestGccTargetPlatform:
    def test_mingw_target_uses_windows_output_suffixes(self, fake_gxx: Path, monkeypatch):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        monkeypatch.setattr(toolchain, "_query_driver_value", lambda option: "x86_64-w64-mingw32" if option == "-dumpmachine" else "")
        assert toolchain.executable_suffix == ".exe"
        assert toolchain.shared_library_suffix == ".dll"
        assert toolchain.import_library_suffix == ".dll.a"

    def test_posix_target_keeps_posix_output_suffixes(self, fake_gxx: Path, monkeypatch):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        monkeypatch.setattr(toolchain, "_query_driver_value", lambda option: "x86_64-linux-gnu" if option == "-dumpmachine" else "")
        assert toolchain.executable_suffix == ""
        assert toolchain.shared_library_suffix == ".so"
        assert toolchain.import_library_suffix == ""


class TestGccCapabilities:
    def test_version_detection_runs_the_compiler(self, fake_gxx: Path):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        assert toolchain.version_string == "11.4.0"
        assert "gcc 11.4.0" in toolchain.description
        assert toolchain.identifier is ToolchainId.GCC

    def test_system_include_dirs_from_driver_query(self, fake_gxx: Path):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        directories = toolchain.system_include_dirs()
        assert [part.name for part in directories] == ["12", "12", "include"]
        assert all(part.as_posix().startswith("/usr/include") for part in directories)

    def test_system_include_report_parser(self):
        directories = parse_system_include_report(SYSTEM_INCLUDE_REPORT)
        assert [part.as_posix() for part in directories] == [
            "/usr/include/c++/12",
            "/usr/include/x86_64-linux-gnu/c++/12",
            "/usr/include",
        ]

    def test_system_include_report_without_section(self):
        assert parse_system_include_report("no markers here") == []

    def test_missing_compiler_is_a_clear_error(self, tmp_path: Path):
        with pytest.raises(ToolchainError) as excinfo:
            GccToolchain(compiler_path=tmp_path / "missing-g++")
        assert "not found" in str(excinfo.value)

    def test_validate_reports_missing_compiler(self, fake_gxx: Path):
        toolchain = GccToolchain(compiler_path=fake_gxx)
        fake_gxx.unlink()  # compiler disappeared after construction
        with pytest.raises(ToolchainError, match="compiler not found"):
            toolchain.validate()


class TestRealGccCapabilities:
    """Capability detection against the real system compiler (when present)."""

    def test_real_gcc_reports_system_includes(self):
        from nukebuild.toolchains.posix import GccToolchain as Real

        try:
            toolchain = Real()
        except ToolchainError:
            pytest.skip("g++ is not available on this platform")
        directories = toolchain.system_include_dirs()
        assert directories, "a real compiler must report system include dirs"
        assert any("include" in str(part) for part in directories)


class TestClangWindowsTargetSuffixes:
    def test_windows_target_uses_native_output_suffixes(self, tmp_path: Path, monkeypatch):
        compiler = write_stub(tmp_path, "clang++", DRIVER_STUB)
        toolchain = ClangToolchain(compiler_path=compiler)
        monkeypatch.setattr(toolchain, "_query_driver_value", lambda option: "x86_64-w64-windows-gnu")
        assert toolchain.executable_suffix == ".exe"
        assert toolchain.shared_library_suffix == ".dll"

    def test_non_windows_target_keeps_posix_suffixes(self, tmp_path: Path, monkeypatch):
        compiler = write_stub(tmp_path, "clang++", DRIVER_STUB)
        toolchain = ClangToolchain(compiler_path=compiler)
        monkeypatch.setattr(toolchain, "_query_driver_value", lambda option: "x86_64-unknown-linux-gnu")
        assert toolchain.executable_suffix == ""
        assert toolchain.shared_library_suffix == ".so"


class TestClangToolchain:
    def test_identifier_and_commands(self, tmp_path: Path):
        clang = write_stub(tmp_path, "clang++", "#!/usr/bin/env python3\nprint('Ubuntu clang version 14.0.0-1')\n")
        toolchain = ClangToolchain(compiler_path=clang)
        assert toolchain.identifier is ToolchainId.CLANG
        assert toolchain.version_string == "14.0.0"
        assert toolchain.description.startswith("clang 14.0.0")
        command = toolchain.compile_command(settings(), Path("/out/main.o"))
        assert command.argv[0] == str(clang)
        assert "-std=c++17" in command.argv


class TestClangDiscoveryAndValidation:
    def test_clang_prefers_llvm_ar_sibling(self, tmp_path: Path):
        compiler = write_stub(tmp_path, "clang++", "#!/usr/bin/env python3\nprint('clang version 18.1.2')\n")
        llvm_ar = write_stub(tmp_path, "llvm-ar", "#!/usr/bin/env python3\nraise SystemExit(0)\n")
        toolchain = ClangToolchain(compiler_path=compiler)
        command = toolchain.archive_command(
            ArchiveSettings(target="core", profile="debug", objects=(Path("/obj/core.o"),)),
            Path("/out/libcore.a"),
        )
        assert Path(command[0]) == llvm_ar

    def test_clang_validate_checks_driver_and_archiver(self, tmp_path: Path):
        compiler = write_stub(tmp_path, "clang++", "#!/usr/bin/env python3\nprint('clang version 18.1.2')\n")
        write_stub(tmp_path, "llvm-ar", "#!/usr/bin/env python3\nraise SystemExit(0)\n")
        ClangToolchain(compiler_path=compiler).validate()

    def test_clang_validate_rejects_missing_archiver(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        compiler = write_stub(tmp_path, "clang++", "#!/usr/bin/env python3\nprint('clang version 18.1.2')\n")
        monkeypatch.setattr("nukebuild.toolchains.posix.shutil.which", lambda _name: None)
        with pytest.raises(ToolchainError, match="llvm-ar or ar"):
            ClangToolchain(compiler_path=compiler).validate()

    def test_clang_driver_discovery_is_cached_and_force_refreshes(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        from nukebuild.toolchains.discovery import discover_llvm_driver

        home = tmp_path / "nukebuild-home"
        first_bin = tmp_path / "first-bin"
        second_bin = tmp_path / "second-bin"
        first_bin.mkdir()
        second_bin.mkdir()
        first = write_stub(first_bin, "clang++", "#!/usr/bin/env python3\nprint('clang version 17.0.0')\n")
        second = write_stub(second_bin, "clang++", "#!/usr/bin/env python3\nprint('clang version 18.0.0')\n")
        monkeypatch.setenv("NUKEBUILD_HOME", str(home))
        monkeypatch.setenv("PATH", str(first_bin))
        assert discover_llvm_driver("clang++", cache_key="clang-test") == first.absolute()
        monkeypatch.setenv("PATH", str(second_bin))
        # A changed search environment invalidates the previous cached path.
        assert discover_llvm_driver("clang++", cache_key="clang-test") == second.absolute()
        monkeypatch.setenv("PATH", str(first_bin))
        assert discover_llvm_driver("clang++", cache_key="clang-test", force_discovery=True) == first.absolute()

    def test_discovery_preserves_clang_driver_symlink_name(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        import os
        from nukebuild.toolchains.discovery import discover_llvm_driver

        if not hasattr(os, "symlink"):
            pytest.skip("symbolic links are unavailable")
        home = tmp_path / "nukebuild-home"
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        real_driver = write_stub(bin_dir, "clang-18", "#!/usr/bin/env python3\nprint('clang version 18.0.0')\n")
        driver_link = bin_dir / "clang++"
        driver_link.symlink_to(real_driver)
        monkeypatch.setenv("NUKEBUILD_HOME", str(home))
        monkeypatch.setenv("PATH", str(bin_dir))
        from nukebuild.toolchains import discovery
        # Isolate PATH lookup from machine-wide LLVM installations and PATHEXT.
        monkeypatch.setattr(discovery.shutil, "which", lambda _name: str(driver_link))
        discovered = discover_llvm_driver("clang++", cache_key="clang-symlink-test", force_discovery=True)
        assert discovered.name == "clang++"
        assert discovered.is_symlink()


class TestGccDiscoveryAndValidation:
    def test_discovery_is_persisted_and_reused(self, tmp_path: Path, monkeypatch):
        from nukebuild.toolchains import discovery

        compiler = write_stub(tmp_path, "g++", DRIVER_STUB)
        monkeypatch.setenv("NUKEBUILD_HOME", str(tmp_path / "global"))
        monkeypatch.setenv("PATH", str(tmp_path))
        monkeypatch.setattr(discovery.shutil, "which", lambda name: str(compiler) if name == "g++" else None)

        first = discovery.discover_gcc_driver()
        assert first == compiler.absolute()
        saved = discovery.GlobalStorage().read_toolchains()["gcc"]
        assert saved["path"] == str(compiler.absolute())

        # A cached path is used without repeating PATH lookup.
        monkeypatch.setattr(discovery.shutil, "which", lambda name: pytest.fail("unexpected rediscovery"))
        assert discovery.discover_gcc_driver() == first

    def test_force_discovery_bypasses_cache(self, tmp_path: Path, monkeypatch):
        from nukebuild.toolchains import discovery

        first = write_stub(tmp_path / "first", "g++", DRIVER_STUB)
        second = write_stub(tmp_path / "second", "g++", DRIVER_STUB)
        monkeypatch.setenv("NUKEBUILD_HOME", str(tmp_path / "global"))
        monkeypatch.setenv("PATH", str(tmp_path / "first"))
        selected = {"path": str(first)}
        monkeypatch.setattr(discovery.shutil, "which", lambda name: selected["path"])
        assert discovery.discover_gcc_driver() == first.absolute()
        selected["path"] = str(second)
        assert discovery.discover_gcc_driver(force_discovery=True) == second.absolute()

    def test_target_triple_and_architecture(self, tmp_path: Path):
        compiler = write_stub(
            tmp_path,
            "g++",
            """import sys
if '-dumpmachine' in sys.argv:
    print('x86_64-w64-mingw32')
elif '-print-sysroot' in sys.argv:
    print('')
elif '--version' in sys.argv:
    print('g++ (GCC) 14.2.0')
elif '-v' in sys.argv:
    pass
""",
        )
        toolchain = GccToolchain(compiler_path=compiler)
        assert toolchain.target_triple == "x86_64-w64-mingw32"
        assert toolchain.architecture == "x86_64"
        assert toolchain.sysroot is None

    def test_validate_requires_archiver(self, tmp_path: Path, monkeypatch):
        from nukebuild.toolchains import posix

        compiler = write_stub(tmp_path, "g++", DRIVER_STUB)
        monkeypatch.setattr(posix.shutil, "which", lambda name: None)
        toolchain = GccToolchain(compiler_path=compiler)
        with pytest.raises(ToolchainError, match="required tool"):
            toolchain.validate()

    def test_validate_accepts_gcc_ar_before_generic_ar(self, tmp_path: Path):
        compiler = write_stub(tmp_path, "g++", DRIVER_STUB)
        gcc_ar = write_stub(tmp_path, "gcc-ar", "print('GNU ar')")
        write_stub(tmp_path, "ar", "print('generic ar')")
        toolchain = GccToolchain(compiler_path=compiler)
        toolchain.validate()
        assert toolchain.archiver_path == gcc_ar

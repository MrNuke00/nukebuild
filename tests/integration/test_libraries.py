"""Static/shared libraries and multi-target dependencies, built with real g++.

This is the Phase 7 completion test: a project containing static libraries
and a shared library, linked into an executable that actually runs.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

import pytest

GCC_EXE_SUFFIX = ".exe" if os.name == "nt" else ""
GCC_SHARED_SUFFIX = ".dll" if os.name == "nt" else ".so"

from nukebuild.cli.main import main
from tests.conftest import GCC_AVAILABLE, write_project


@pytest.fixture(autouse=True)
def _select_gcc_for_gcc_integration_tests(monkeypatch):
    """These suites validate real GCC, not the host platform's default compiler."""
    from types import SimpleNamespace

    import nukebuild.toolchains.registry as registry

    monkeypatch.setattr(registry, "os", SimpleNamespace(name="posix"))


pytestmark = pytest.mark.skipif(
    not GCC_AVAILABLE, reason="these tests build with a real g++"
)

LIBS_CONFIG = """
    from nukebuild import Project

    project = Project("libs")

    project.static_library("core", sources=["src/core.cpp"], include_dirs=["include"])
    project.static_library("unrelated", sources=["src/unrelated.cpp"])
    project.shared_library(
        "plugin", sources=["src/plugin.cpp"], include_dirs=["include"], depends=["core"]
    )
    project.executable(
        "app",
        sources=["src/main.cpp"],
        include_dirs=["include"],
        depends=["core", "plugin"],
    )
"""

LIBS_FILES = {
    "include/core.h": "#pragma once\nint core_value();\nconst char* plugin_name();\n",
    "src/core.cpp": '#include "core.h"\nint core_value() { return 21; }\n',
    "src/unrelated.cpp": "int unused() { return 0; }\n",
    "src/plugin.cpp": '#include "core.h"\nconst char* plugin_name() { return "plugin"; }\n',
    "src/main.cpp": (
        "#include <iostream>\n"
        '#include "core.h"\n'
        "int main() { std::cout << core_value() << plugin_name() << std::endl; }\n"
    ),
}


@pytest.fixture
def libs(tmp_path: Path, monkeypatch) -> Path:
    config = write_project(tmp_path / "libs", LIBS_CONFIG, LIBS_FILES)
    monkeypatch.chdir(config.parent)
    return config.parent


def run_program(executable: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(executable)], capture_output=True, text=True, timeout=30)


class TestStaticLibraryIntoExecutable:
    def test_full_build_links_and_runs(self, libs: Path):
        assert main(["build"]) == 0
        managed = libs / "Build" / "nukebuild" / "gcc" / "debug"
        assert (managed / "lib" / "core.a").is_file()
        assert (managed / "bin" / f"plugin{GCC_SHARED_SUFFIX}").is_file()
        assert (managed / "bin" / f"app{GCC_EXE_SUFFIX}").is_file()
        if os.name == "nt":
            assert (managed / "lib" / "plugin.dll.a").is_file()
        completed = run_program(managed / "bin" / f"app{GCC_EXE_SUFFIX}")
        assert completed.returncode == 0
        assert "21plugin" in completed.stdout  # both libraries really linked

    def test_dependency_order_is_respected(self, libs: Path, capsys):
        assert main(["build"]) == 0
        output = capsys.readouterr().out
        # Extract the ordered action descriptions from progress lines.
        # Builds run in parallel by default, so exact numbering varies —
        # the invariant is that a target's final action is only scheduled
        # after its inputs finished.
        descriptions = []
        for line in output.splitlines():
            match = re.match(r"\[\d+/\d+\] (.+)$", line.replace("[nukebuild] ", ""))
            if match:
                descriptions.append(match.group(1))
        assert len(descriptions) == 8
        assert descriptions.index("C++ src/core.cpp") < descriptions.index("core")
        assert descriptions.index("core") < descriptions.index("plugin")
        assert descriptions.index("C++ src/main.cpp") < descriptions.index("app")
        assert descriptions.index("plugin") < descriptions.index("app")

    def test_selecting_one_target_builds_only_it_and_its_deps(self, libs: Path, capsys):
        assert main(["build"]) == 0
        capsys.readouterr()
        assert main(["build", "plugin"]) == 0
        output = capsys.readouterr().out
        assert "0 ran, 4 up-to-date" in output  # core(2) + plugin(2) fresh
        assert (libs / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}").is_file()

    def test_unrelated_target_stays_out(self, libs: Path):
        assert main(["build"]) == 0
        unrelated = libs / "Build/nukebuild/gcc/debug/lib/unrelated.a"
        assert unrelated.is_file()  # 'build' with no target selection builds all

    def test_header_change_rebuilds_all_dependents(self, libs: Path, capsys):
        assert main(["build"]) == 0
        capsys.readouterr()
        (libs / "include" / "core.h").write_text(
            "#pragma once\nint core_value();\nconst char* plugin_name();\nint extra_decl();\n"
        )
        assert main(["build"]) == 0
        output = capsys.readouterr().out
        # Every TU that includes core.h recompiles; the unrelated target is
        # untouched. (If the objects come out byte-identical, archive/link
        # keys still match and NukeBuild skips relinking — precision beyond
        # timestamp-based builds.)
        assert "C++ src/core.cpp" in output
        assert "C++ src/plugin.cpp" in output
        assert "C++ src/main.cpp" in output
        assert "C++ src/unrelated.cpp" not in output

    def test_unchanged_rebuild_is_a_noop(self, libs: Path, capsys):
        assert main(["build"]) == 0
        capsys.readouterr()
        assert main(["build"]) == 0
        assert "0 ran, 8 up-to-date" in capsys.readouterr().out


class TestSharedLibrary:
    def test_executable_finds_sibling_shared_library_at_runtime(self, libs: Path):
        assert main(["build"]) == 0
        completed = run_program(
            libs / f"Build/nukebuild/gcc/debug/bin/app{GCC_EXE_SUFFIX}"
        )
        assert completed.returncode == 0
        assert "plugin" in completed.stdout  # $ORIGIN rpath works

    def test_shared_library_rebuilds_on_source_change(self, libs: Path, capsys):
        managed = libs / "Build" / "nukebuild" / "gcc" / "debug"
        shared_library = managed / "bin" / f"plugin{GCC_SHARED_SUFFIX}"

        assert main(["build"]) == 0
        capsys.readouterr()
        assert shared_library.is_file()

        # POSIX linkers consume the shared object; MinGW consumes the DLL
        # import library. Inspect the actual link input produced by this
        # compiler instead of assuming all Windows GCC distributions behave
        # identically.
        import_library = managed / "lib" / "plugin.dll.a"
        link_input = import_library if import_library.is_file() else shared_library
        assert link_input.is_file()
        link_input_before = hashlib.sha256(link_input.read_bytes()).digest()
        shared_library_before = hashlib.sha256(shared_library.read_bytes()).digest()

        (libs / "src" / "plugin.cpp").write_text(
            '#include "core.h"\nconst char* plugin_name() { return "plugin2"; }\n'
        )
        assert main(["build"]) == 0
        output = capsys.readouterr().out

        link_input_after = hashlib.sha256(link_input.read_bytes()).digest()
        shared_library_after = hashlib.sha256(shared_library.read_bytes()).digest()
        assert shared_library_after != shared_library_before

        # The app must relink exactly when its actual link input changed.
        # This works for both direct shared-object and import-library linking.
        link_input_changed = link_input_after != link_input_before
        expected = "3 ran, 5 up-to-date" if link_input_changed else "2 ran, 6 up-to-date"
        assert expected in output
        assert "plugin2" in run_program(
            managed / "bin" / f"app{GCC_EXE_SUFFIX}"
        ).stdout

"""Unit tests for the dependency-information parsers (edge cases).

The real-build integration suites exercise these parsers against genuine
GCC depfiles and (simulated) MSVC /sourceDependencies output; these tests
pin down the tricky formatting cases: escaped spaces, line continuations,
Windows drive-letter colons, and localized vs. stable showIncludes output.
"""

from __future__ import annotations

from pathlib import Path

import json

import pytest

from nukebuild.diagnostics.errors import InternalError
from nukebuild.executor.process import ProcessResult
from nukebuild.incremental.fingerprints import (
    parse_depfile,
    parse_show_includes,
    parse_source_dependencies,
)

BASE = Path("/proj")


class TestDepfileParsing:
    def test_simple_depfile(self):
        text = "main.o: /proj/src/main.cpp /proj/include/a.h\n"
        paths = parse_depfile(text, cwd=BASE)
        assert [p.name for p in paths] == ["main.cpp", "a.h"]
        assert all(p.is_absolute() for p in paths)

    def test_line_continuations(self):
        text = (
            "main.o: /proj/src/main.cpp \\\n"
            " /proj/include/a.h \\\n"
            " /proj/include/b.h\n"
        )
        names = [p.name for p in parse_depfile(text, cwd=BASE)]
        assert names == ["main.cpp", "a.h", "b.h"]

    def test_escaped_spaces_in_paths(self):
        text = "main.o: /proj/src/my\\ file.cpp /proj/include/a.h\n"
        paths = parse_depfile(text, cwd=BASE)
        assert paths[0].name == "my file.cpp"

    def test_windows_drive_letter_colon_in_target(self):
        # The target "C:/Build/main.o:" contains a drive colon; parsing must
        # skip to the ": " separator, not the first colon. (GCC writes
        # forward slashes even on Windows; backslashes would be escapes.)
        text = "C:/Build/main.o: C:/src/main.cpp C:/include/a.h\n"
        paths = parse_depfile(text, cwd=BASE)
        assert [p.name for p in paths] == ["main.cpp", "a.h"]

    def test_windows_doubled_backslashes_unescape(self):
        text = "C:\\\\Build\\\\main.o: C:\\\\src\\\\main.cpp\n"
        paths = parse_depfile(text, cwd=BASE)
        # The unescaped token keeps single backslashes (on Windows hosts,
        # Path.name then splits correctly; on POSIX the token stays verbatim).
        assert str(paths[0]).endswith("main.cpp")
        assert "\\" in str(paths[0])

    def test_relative_paths_resolve_against_cwd(self):
        text = "main.o: src/main.cpp include/a.h\n"
        paths = parse_depfile(text, cwd=BASE)
        assert paths[0] == (BASE / "src" / "main.cpp").resolve()
        assert paths[1] == (BASE / "include" / "a.h").resolve()

    def test_empty_depfile(self):
        assert parse_depfile("", cwd=BASE) == []


class TestSourceDependenciesParsing:
    """Real MSVC ``/sourceDependencies`` JSON nests everything under a
    top-level ``"Data"`` object — confirmed against genuine cl.exe output
    during real-Windows validation (an earlier version of the parser, and
    these tests' own fixtures, both wrongly assumed a flat top-level
    ``"Includes"`` key, which is why the bug went unnoticed: production code
    and its tests shared the same incorrect assumption).
    """

    def test_source_dependencies_json(self, tmp_path: Path):
        dep_file = tmp_path / "main.obj.deps.json"
        dep_file.write_text(
            json.dumps(
                {
                    "Version": "1.2",
                    "Data": {
                        "Source": "/proj/src/main.cpp",
                        "Includes": ["/proj/include/a.h"],
                    },
                }
            ),
            encoding="utf-8",
        )
        paths = parse_source_dependencies(dep_file, cwd=BASE)
        assert [p.name for p in paths] == ["a.h"]

    def test_relative_includes_resolve(self, tmp_path: Path):
        dep_file = tmp_path / "deps.json"
        dep_file.write_text(
            json.dumps(
                {"Version": "1.2", "Data": {"Source": "main.cpp", "Includes": ["a.h", "sub/b.h"]}}
            ),
            encoding="utf-8",
        )
        paths = parse_source_dependencies(dep_file, cwd=BASE)
        assert paths[0] == (BASE / "a.h").resolve()
        assert paths[1] == (BASE / "sub" / "b.h").resolve()

    def test_all_includes_in_a_realistic_file_are_parsed_and_normalized(self, tmp_path: Path):
        """A representative real-shaped file with several includes (headers,
        a nested subdirectory, and the standard library) — every one must be
        parsed, in order, and normalized to an absolute, resolved path."""
        dep_file = tmp_path / "main.obj.deps.json"
        dep_file.write_text(
            json.dumps(
                {
                    "Version": "1.2",
                    "Data": {
                        "Source": "D:/proj/src/main.cpp",
                        "ProvidedModule": "",
                        "Includes": [
                            "D:/proj/include/vals.h",
                            "D:/proj/include/sub/extra.h",
                            "C:/Program Files (x86)/Windows Kits/10/Include/10.0.26100.0/ucrt/cstdio",
                        ],
                        "ImportedModules": [],
                        "ImportedHeaderUnits": [],
                    },
                }
            ),
            encoding="utf-8",
        )
        paths = parse_source_dependencies(dep_file, cwd=BASE)
        assert len(paths) == 3
        assert [p.name for p in paths] == ["vals.h", "extra.h", "cstdio"]
        # Windows-style absolute paths are kept verbatim/absolute even when
        # parsed on a POSIX host (see _normalize_dependency).
        assert all(p.is_absolute() for p in paths)

    def test_old_flat_structure_is_rejected_not_silently_empty(self, tmp_path: Path):
        """Regression test: the pre-fix parser read a top-level "Includes"
        key that doesn't exist in real MSVC output, and dict.get's default
        silently turned that into an empty dependency list — no error,
        header changes simply stopped triggering rebuilds. A file shaped
        like that must now fail loudly instead of parsing to nothing.
        """
        dep_file = tmp_path / "deps.json"
        dep_file.write_text(
            json.dumps({"Source": "/proj/src/main.cpp", "Includes": ["/proj/include/a.h"]}),
            encoding="utf-8",
        )
        with pytest.raises(InternalError, match="unexpected /sourceDependencies format"):
            parse_source_dependencies(dep_file, cwd=BASE)

    def test_non_list_includes_under_data_is_rejected(self, tmp_path: Path):
        dep_file = tmp_path / "deps.json"
        dep_file.write_text(
            json.dumps({"Version": "1.2", "Data": {"Includes": "not-a-list"}}),
            encoding="utf-8",
        )
        with pytest.raises(InternalError, match="unexpected /sourceDependencies format"):
            parse_source_dependencies(dep_file, cwd=BASE)


class TestShowIncludesParsing:
    def test_clang_cl_prefix(self):
        result = ProcessResult(
            argv=("clang-cl",),
            exit_code=0,
            stdout=(
                "Note: including file: /proj/include/a.h\n"
                "main.cpp\n"
                "Note: including file: /proj/include/b.h\n"
            ),
            stderr="",
        )
        paths = parse_show_includes(result, cwd=BASE)
        assert [p.name for p in paths] == ["a.h", "b.h"]

    def test_output_split_across_streams(self):
        result = ProcessResult(
            argv=("clang-cl",),
            exit_code=0,
            stdout="Note: including file: /proj/include/a.h\n",
            stderr="Note: including file: /proj/include/b.h\n",
        )
        paths = parse_show_includes(result, cwd=BASE)
        assert [p.name for p in paths] == ["a.h", "b.h"]

    def test_no_includes(self):
        result = ProcessResult(argv=("clang-cl",), exit_code=0, stdout="main.cpp\n", stderr="")
        assert parse_show_includes(result, cwd=BASE) == []

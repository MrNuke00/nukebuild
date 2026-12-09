# NukeBuild

A Python-based build system for C++ projects: describe your project in a
`build.py` file, then configure, build, test, clean and run it with one CLI.

```python
# build.py
from nukebuild import Project

project = Project("MyCppProject", version="1.2.0")

project.static_library("core", sources=["Core/**/*.cpp"], include_dirs=["Include"])
project.executable(
    "app",
    sources=["Source/*.cpp"],
    include_dirs=["Include"],
    defines=["MYAPP_VERSION=2"],
    cpp_standard="20",
    depends=["core"],
)
project.set_default_target("app")

# Optional CTest-style test registration
project.executable("unit_tests", sources=["Tests/*.cpp"])
project.test("unit", command="unit_tests", working_directory="Tests")
```

```text
$ nukebuild build
$ nukebuild run
$ nukebuild test
```

NukeBuild has **one build engine**: the CLI builds from the terminal, and
the Zed / VS Code / Visual Studio integrations are generated files that
invoke that same CLI — no IDE ever builds through a second system.

## Why NukeBuild

- **Real configuration language.** Your build script is trusted Python:
  loops, variables and functions instead of another declarative syntax.
- **Honest incremental builds.** Rebuild decisions use SHA-256 content
  fingerprints (source, headers, flags, compiler version) — never
  timestamps — and header dependencies come from the compiler itself
  (GCC/Clang depfiles, MSVC `/sourceDependencies`).
- **Parallel by default.** Independent compilations run concurrently
  (`-j N` to control), with exact dependency ordering guaranteed.
- **Toolchain aware, developer friendly.** On Windows, MSVC is located via
  `vswhere` (never assumed on PATH) and the INCLUDE/LIB environment is
  constructed for you — no developer prompt required. Compiler
  *discovery*, *capability detection* (version, system include
  directories) and *validation* are cleanly separate operations.
- **Editor integration that isn't a lie.** `compile_commands.json` is
  generated from the *actual* build commands, IntelliSense config carries
  the resolved compiler path, language standard, Windows SDK version and
  system include directories, and generated task files merge into your
  existing configuration instead of overwriting it.
- **Lightweight interactive setup.** `nukebuild init` uses a portable terminal
  wizard with arrow-key selection and editable prompts to create a ready-to-build
  project; the rest of the build engine remains Python-native.

## Installation

```text
pip install nukebuild
```

Python 3.9 or newer. Development install from a checkout:

```text
pip install -e .[dev]
```

## Quick start

1. Create a starter project with the interactive wizard:

   ```text
   nukebuild init
   ```

   Or create one non-interactively:

   ```text
   nukebuild init --no-interactive --name hello --template executable
   ```

2. To configure an existing project manually, create `build.py` in your C++ project:

   ```python
   from nukebuild import Project

   project = Project("hello")
   project.executable("hello", sources=["*.cpp"], cpp_standard="17")
   ```

3. Build and run:

   ```text
   nukebuild build
   nukebuild run
   ```

4. Generate editor integration (optional):

   ```text
   nukebuild ide generate vscode   # or: zed | visualstudio
   nukebuild compdb                # compile_commands.json for clangd
   ```

Run `nukebuild doctor` to see which toolchains were discovered on your
machine — and `nukebuild doctor --verbose` for each toolchain's compiler
path and system include directories.

## What lands where

Everything NukeBuild generates lives under one managed directory (default
`Build/nukebuild/`, configurable via `Project(..., build_dir=...)`):

```text
Build/nukebuild/
├── gcc/debug/           # <toolchain>/<profile>
│   ├── obj/<target>/    # objects + dependency files
│   ├── bin/              # executables and shared libraries
│   └── lib/              # static libraries and import libraries
├── state.json           # incremental-build state
├── configure.json       # selected toolchain configuration
└── cache.json           # persistent project cache variables
```

`nukebuild clean` removes generated build artifacts while preserving
`configure.json` and `cache.json`. User-wide MSVC discovery data is stored
outside the installed package in the platform's local user-data directory.

## Documentation

| Document | Contents |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | Design, layering, decisions, roadmap, support matrix |
| [docs/api.md](docs/api.md) | Configuration API reference (`build.py`) |
| [docs/cli.md](docs/cli.md) | CLI reference: commands, options, exit codes |
| [docs/toolchains.md](docs/toolchains.md) | Toolchain discovery/capabilities/validation, MSVC specifics, support levels |
| [docs/ide-integration.md](docs/ide-integration.md) | Zed, VS Code, Visual Studio, clangd/LSP |
| [docs/testing.md](docs/testing.md) | Test strategy: what is tested, and how |

Examples live in [examples/](examples/) — each is a complete, buildable
project.

## Support levels (honesty first)

| Capability | Level |
| --- | --- |
| Full pipeline (build/run, incremental, parallel) on Linux + GCC | supported & tested |
| Full pipeline on Windows + MSVC | supported — validated against a simulated toolchain; real-Windows validation pending |
| Clang / clang-cl adapters | Clang: real POSIX build validation; clang-cl: implemented, Windows validation pending |
| Zed / VS Code / Visual Studio file generation | generated to documented formats; live-editor validation pending |

See [docs/architecture.md](docs/architecture.md#2-support-matrix) for the
full matrix and the roadmap for closing the remaining gaps.

## Status

Alpha (0.1.8). MIT licensed — see [LICENSE](LICENSE). Known limitations
are listed in the changelog and the toolchain documentation.

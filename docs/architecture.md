# NukeBuild — Architecture Document

Status: implemented through Phase 12 of the roadmap (0.1.4); see
docs/architecture.md §16 and CHANGELOG.md for the completion state.
Companion to: Phase 0 Technical Report (repository investigation).
This document is the Phase 1 deliverable: product scope, architecture,
support matrix and roadmap.

---

## 1. Product Scope

NukeBuild is a Python-based build system for C++ projects, delivered as two artifacts:

1. **The `nukebuild` Python package** — public API, project configuration model, compiler
   management, build graph, build planner, execution engine, incremental build state, and
   IDE integration infrastructure.
2. **The `nukebuild` CLI** — configures, builds, cleans, rebuilds, runs, inspects and
   diagnoses C++ projects.

The developer workflow:

```
MyCppProject/
├── build.py          ← Python build configuration (uses the public API)
├── Source/
│   ├── Main.cpp
│   └── Application.cpp
├── Include/
└── Build/                ← all NukeBuild-generated output lives here
```

```python
# build.py
from nukebuild import Project

project = Project("MyCppProject")
project.executable("app", sources=["Source/*.cpp"], include_dirs=["Include"])
```

```text
$ nukebuild build
```

### 1.1 MVP (first release, 0.1.x)

- Python configuration file (`build.py`) with a typed, documented public API.
- Executable, static library and shared library targets with target-to-target dependencies.
- Build profiles (Debug / Release), preprocessor definitions, include directories,
  C++ standard selection, extra compiler/linker options.
- Glob and explicit source registration; source/header validation.
- Toolchains: MSVC (Windows, discovered via vswhere — never assumed on PATH),
  GCC, Clang, Clang-cl (each behind one abstraction), with discovery,
  capability detection and validation as separate operations.
- Incremental builds driven by content fingerprints + compiler-reported header
  dependencies, persisted in a NukeBuild-managed state file.
- Parallel compilation with `-j`, correct dependency ordering, safe cancellation.
- Compilation database (`compile_commands.json`) generated from the real build plan.
- IDE integrations that all delegate to the same CLI: Zed tasks, VS Code tasks +
  IntelliSense config (compiler path, standard, Windows SDK version, system includes),
  and Visual Studio Open Folder configuration (`CppProperties.json`, `tasks.vs.json`, and `launch.vs.json`).
- Clear diagnostics with distinct error classes and stable exit codes.
- Zero runtime dependencies (Python standard library only), typed, tested.

### 1.2 Non-goals (explicitly out of scope for 0.1.x)

Distributed compilation, remote build caches, a third-party package manager,
plugin marketplace, VSIX extension, and a graphical project editor — per the
project specification §12. Precompiled headers, resource compilation and custom
build steps are deferred (tracked in the roadmap).

### 1.3 Design priorities (from the project specification)

1. Clean, layered architecture with separation of responsibilities.
2. Reliable compilation and linking; never silently ignore failures.
3. Extensibility (new toolchains, new IDEs) without redesigning the core.
4. Good developer experience: clear errors, fast no-op builds, useful CLI.
5. Cross-platform architecture — even where a platform is not yet *tested*.
6. Honesty: no capability is claimed "supported" until tested; support levels are
   distinguished explicitly (see §2).

---

## 2. Support Matrix

Support levels used throughout this project:

- **Supported & tested** — implemented and verified by automated tests in CI.
- **Supported (simulated)** — implemented and verified against a faithful simulation
  (e.g. fake MSVC toolchain), but not yet validated on the real platform.
- **Implemented, not tested** — code exists with unit coverage of pure logic, but no
  verification against a real installation. Must not be advertised as working.
- **Not supported.**

| Capability | Platform / Toolchain | Level (0.1.4) |
| --- | --- | --- |
| Full build pipeline (compile/link/run, incremental, parallel) | Linux + GCC | Supported & tested |
| Full build pipeline | Windows + MSVC (VS2019/2022, VSwhere discovery) | Supported (simulated) |
| Full build pipeline | Windows + clang-cl | Implemented, real-Windows validation pending |
| Build pipeline | Linux/macOS + Clang | Implemented; real Linux build/run/incremental integration test (conditional on clang++) |
| System include directory detection | GCC/Clang (driver query), MSVC (constructed env) | Supported & tested (real GCC; simulated MSVC) |
| compile_commands.json generation | all toolchains | Supported & tested (content); clangd use validated on Linux |
| Zed task generation | all | Generated to documented format; structure tested |
| VS Code tasks + IntelliSense config (compilerPath, cppStandard, windowsSdkVersion) | all | Generated to documented format; structure tested |
| Visual Studio 2022–2026 Open Folder integration (CppProperties/tasks/launch JSON) | Windows + MSVC/clang-cl/GCC | Implemented, not yet validated in a live VS session |
| Python | 3.9 – 3.12 | Supported & tested (3.12 in CI; 3.9 in the CI matrix) |

Windows/MSVC has been validated locally with a real Visual Studio 2022
installation (MSVC 14.44) and Windows SDK. The dedicated real-MSVC integration
test removes Developer Prompt environment variables, exercises vswhere-based
discovery, builds and runs an executable, and verifies incremental no-op behavior.
The simulated MSVC suite separately exercises discovery against a fake VS layout,
argument generation, `/sourceDependencies` parsing, compile/link/archive execution
via stub `cl`/`link`/`lib` programs, response files, import libraries, and
incremental invalidation. Broader Windows/Visual Studio coverage and live-editor
validation remain follow-up work.

---

## 3. Layered Architecture

```
Developer configuration (build.py, uses public API)
        │
        ▼
Configuration Loader ── exec + validate ──► Project Data Model
                                            │
        ┌───────────────────────────────────┤
        ▼                                   ▼
   Build Graph ──order──► Build Planner ──actions──► Toolchain Resolution
                                            │              (argv generation)
                                            ▼
                                    Build Executor (sequential → parallel)
                                            │
                                            ▼
                              Build Artifacts + Incremental State
```

Rules enforced by layering:

- The **core** (model, graph, planner, toolchains, executor, incremental) is
  independent of the CLI and of IDEs. The CLI is a thin driver; IDE integrations
  generate files that *invoke the CLI* — no IDE implements its own build logic.
- Configuration, planning and execution are separate phases with separate data
  structures (`ProjectModel` → `BuildPlan` → execution results).
- Compiler-specific behavior lives only inside toolchain adapters. The project
  model stores *intent* (e.g. `optimization="speed"`), never MSVC/GCC flags.
- No circular imports: `model` imports nothing from above; `graph`/`planner` import
  `model`; `toolchains` import `planner.settings`; `executor` imports `planner` +
  `toolchains`; `cli`/`ide` import everything but are imported by nobody.
  (`planner/__init__` deliberately re-exports only settings for exactly this reason.)

### Persistent state and cache

NukeBuild keeps three kinds of state separate:

- `state.json` is build-execution state (fingerprints and dependency data) used
  by incremental builds.
- Project cache variables live in `<build_dir>/nukebuild/cache.json` and are
  declared through `Project.cache_variable()`. They are scalar, typed values
  that can be overridden with `-D NAME[:TYPE]=VALUE` and are retained by
  `clean`.
- Machine-specific MSVC/Windows SDK discovery metadata lives in the user's
  local NukeBuild data directory, never inside the installed Python package.
  Cached paths are validated before use, entries expire after 24 hours, and
  `--rediscover` bypasses the cache. An active Visual Studio Developer Prompt
  always takes precedence over the global discovery cache.

This keeps project configuration shareable: a project can declare a variable
and a default, while each developer stores their own local library/SDK paths in
the ignored build directory rather than committing machine-specific paths.

## 4. Package Layout

```
NukeBuild/
├── pyproject.toml            PEP 621 metadata, setuptools backend, console script
├── README.md, LICENSE, CHANGELOG.md, MANIFEST.in, .gitignore
├── .github/workflows/ci.yml  Linux (full suite ×2 pythons), Windows (unit + simulated)
├── docs/                      architecture.md (this file), api.md, cli.md,
│                              toolchains.md, ide-integration.md, testing.md
├── examples/                  01-hello … 04-debug-release (working C++ projects)
├── tests/
│   ├── unit/                  model, loader, graph, planner, toolchains (MSVC,
│   │                          GCC, clang-cl), dependency parsers, compile-commands,
│   │                          IDE generation, CLI, packaging
│   └── integration/           real-GCC, simulated-MSVC + real-MSVC suites
└── src/nukebuild/
    ├── __init__.py            public API re-exports + __version__
    ├── __main__.py            python -m nukebuild
    ├── _version.py            single source of truth for the version
    ├── py.typed
    ├── api/                   public, developer-facing configuration API (Project)
    ├── model/                 validated internal data model (ProjectModel, targets,
    │                          profiles, toolchain IDs, output layout)
    ├── configuration/         build.py discovery, loading, validation
    ├── graph/                 target dependency DAG: cycles, ordering, stages
    ├── planner/               ProjectModel → explicit BuildPlan (actions + settings)
    ├── toolchains/            Toolchain abstraction; msvc, posix (gcc/clang),
    │                          clang-cl, registry (discovery/probe/resolve)
    ├── executor/              process execution, sequential/parallel runner,
    │                          compilation database generation
    ├── incremental/           fingerprints, dependency-file parsers, build state
    ├── cache/                 typed project cache variables + per-user discovery storage
    ├── diagnostics/           error hierarchy, console reporting, diagnostic records
    ├── ide/                   DevelopmentEnvironment contract + environment
    │                          registry; Zed, VS Code, Visual Studio
    │                          implementations (+ safe merge)
    └── utilities/             JSON I/O (atomic), glob resolution
```

---

## 5. Public Python API

The API is what developers type inside `build.py`. It is a *builder*: it collects
declarations and converts them into a validated `ProjectModel` when the loader asks.

```python
from nukebuild import Project

project = Project(
    "MyCppProject",
    version="1.2.0",
    default_profile="debug",     # "debug"/"release" exist by default
    build_dir="Build",           # everything NukeBuild writes goes under Build/nukebuild/
)

project.executable(
    "app",
    sources=["Source/*.cpp"],            # globs or explicit paths, relative to config
    include_dirs=["Include"],
    defines=["MYAPP_VERSION=2"],
    cpp_standard="20",
    depends=["core"],
)

project.static_library("core", sources=["Core/**/*.cpp"], include_dirs=["Core/Include"])
project.shared_library("plugin", sources=["Plugin/*.cpp"], depends=["core"])

project.profile(                          # extend or override a profile
    "release",
    optimization="speed",                 # intent — mapped per toolchain
    debug_info=False,
    defines=["NDEBUG"],
)

project.set_default_target("app")
```

API rules:

- Keyword-only arguments after the name; type-hinted; docstrings on every method.
- Profiles express *intent* (`optimization`, `debug_info`, `debug_runtime`,
  `defines`, `compile_options`, `link_options`) — toolchains map intent to flags
  (`/O2` vs `-O2`, `/MDd` vs none). Escape hatches (`compile_options`) exist for
  toolchain-specific flags and are documented as such.
- Per-target profile overrides: `profiles={"release": {"defines": [...]}}`.
- Glob patterns (`*`, `**`, `?`, `[...]`) are resolved relative to the directory of
  `build.py`, sorted deterministically. A pattern that matches nothing is an
  error (typo protection), listing the pattern.
- The configuration file is *trusted Python code* executed by the loader — this is
  stated in the docs; no sandbox is claimed.

## 6. Configuration Loading

- Explicit path (`--config`) or automatic discovery: walk up from the CWD until a
  `build.py` is found; clear error if none.
- Loading executes the file with `__file__` set, **without** putting the config's
  directory on `sys.path` (a file named `build.py` cannot shadow the installed
  package). After execution the loader scans the module namespace for the single
  `Project` instance; zero or multiple instances is a configuration error.
- `ProjectModel` construction validates: unique target names, existing dependencies,
  resolvable sources, define syntax (`NAME` or `NAME=value`), allowed C++ standards,
  profile references, and build-directory safety (must stay inside the project root).
- Configuration errors are reported with the originating file and line where
  available (exceptions raised by the config code are re-wrapped with the file/line
  from the traceback).

## 7. Project Data Model

`ProjectModel` / `TargetModel` / `ProfileModel` are frozen dataclasses:

| Concept | Fields (essentials) |
| --- | --- |
| ProjectModel | name, version, root_dir, build_dir, targets (ordered dict), profiles, default_profile, default_target |
| TargetModel | name, kind (executable/static_library/shared_library), sources, include_dirs, defines, compile_options, link_options, dependencies, cpp_standard, profile_overrides |
| ProfileModel | name, optimization, debug_info, debug_runtime, defines, compile_options, link_options |
| OutputLayout | computes `Build/nukebuild/<toolchain>/<profile>/{obj,bin,lib}` paths + state/configure file locations |

Default profiles `debug` (no optimization, debug info, debug runtime) and `release`
(speed optimization, no debug info) are always registered and can be overridden.

Object file names flatten the project-relative source path with an *injective*
escaping (`_` → `__`, `/` → `_`): distinct sources always produce distinct object
names (`src/a.cpp` → `src_a.cpp.o`, `src_a.cpp` → `src__a.cpp.o`) while common
names stay readable.

## 8. Build Graph

`BuildGraph` is a directed graph over targets. It detects missing dependencies at
construction, detects cycles with an exact cycle path in the error, produces a
deterministic topological order (stable: dependency order, then registration
order), and produces *execution stages* — groups of targets that may build
concurrently. Executables cannot be depended upon (validation error).

## 9. Build Planner

The planner converts `(ProjectModel, profile, toolchain, requested targets)` into an
explicit `BuildPlan`: ordered `CompileAction` / `ArchiveAction` / `LinkAction` records.
Each action carries its `CompileSettings`/`LinkSettings` (toolchain-independent), the
output path, the target, and a stable fingerprint key. Argument vectors are produced
by the toolchain from the settings, so:

- `nukebuild build --dry-run` can print the plan without a compiler;
- `compile_commands.json` contains the *actual* build commands (never a
  reconstruction), by construction.

## 10. Toolchain Architecture

`Toolchain` is the single seam for compiler-specific behavior, with three
deliberately separated operations:

```
Discovery                Capability detection                 Validation
(vswhere / PATH)         version_string                        validate()
                         compiler_executable
                         system_include_dirs()
```

```
kind, version_string, validate()
compile_command(CompileSettings) -> argv (+ dep-capture spec)
archive_command(ArchiveSettings) -> argv
link_command(LinkSettings) -> argv
environment() -> process env (e.g. INCLUDE/LIB for MSVC)
dep_style -> DEPFILE | SOURCE_DEPENDENCIES | SHOW_INCLUDES
```

- **MSVC discovery** (Windows): locate `vswhere.exe` under
  `…\Microsoft Visual Studio\Installer`, query all installations with the
  C++ workload (`Microsoft.VisualStudio.Component.VC.Tools.x86.x64`), and select
  the newest complete MSVC toolset. Incomplete toolsets are skipped. If the
  environment was initialized by `vcvars` (`VCToolsInstallDir` present), that
  exact toolset directory is used. The newest complete Windows 10/11 SDK is
  selected; required headers and x64 libraries are validated. `cl.exe` is never
  assumed to be on PATH. Core VC/SDK environment variables are constructed for
  child processes — NukeBuild does not require a developer prompt.
- **Capability detection**: the toolset version (MSVC) or `--version` output
  (GCC/Clang) identifies the compiler for fingerprints; `system_include_dirs()`
  reports VC + SDK directories (MSVC) or the driver's own
  `#include <...> search starts here:` list (GCC/Clang, via `-E -xc++ -v -`) —
  cached per instance, and used by `doctor` and IDE generation, never by build
  commands.
- **GCC/Clang**: discovered on PATH (`g++`/`clang++`); dependency capture via
  `-MMD -MF` depfiles.
- **clang-cl**: MSVC-style flags; may reuse the MSVC-discovered environment.
- Long MSVC command lines use response files (`@file`) to respect the 32 KiB
  Windows process limit — generated inside the managed build directory.
- Version strings participate in incremental fingerprints, so a toolchain upgrade
  triggers a rebuild.

## 11. Build Execution & Incremental State

- All processes are invoked with argument **lists** (`subprocess` without shell);
  output is captured; missing executables become `ToolchainError` with the path.
- Sequential first, then parallel: compiles run concurrently within an
  action-level DAG (a target's archive/link waits for its compiles; a link waits
  for its dependencies' final actions), default jobs = CPU count, `-j N` override
  (`< 1` is a usage error). On failure: no new tasks start, running tasks finish,
  exit code 1 with the raw compiler output preserved. Cancellation is safe: state
  is saved atomically after every completed action, so an interrupted build
  resumes correctly on the next run.
- Incremental: every action has a fingerprint = SHA-256 over canonical JSON of
  {toolchain id+version, profile, target, source, **full argument vector**,
  output, input content hashes}. After each compile, compiler-reported header
  dependencies (`.d` depfiles or MSVC `/sourceDependencies` JSON) are recorded.
  An action is up-to-date only if its output exists, its stored fingerprint
  matches, and the recorded header set + content hashes still match. Anything
  else rebuilds. Up-to-date decisions are made lazily, in dependency order, so
  "objects rebuilt but link skipped" can never happen — and if recompiled
  objects come out byte-identical, relinking is correctly skipped.
- State persists at `Build/nukebuild/state.json` (atomic writes; a corrupt file
  never breaks builds — it just means a full rebuild). "Up-to-date because the
  object file exists" is never sufficient, per specification.
- `clean` removes generated build artifacts under `Build/nukebuild/` while
  preserving `cache.json` and `configure.json`; `rebuild` ignores the up-to-date
  checks but does not delete first.
- Project cache variables persist in `Build/nukebuild/cache.json`. Machine-wide
  MSVC discovery metadata is stored outside the installed package in the user's
  local NukeBuild data directory, validated before reuse and refreshed after 24h
  or with `--rediscover`.

## 12. CLI Structure

```
nukebuild --version | --help
nukebuild configure [options]                 resolve+validate toolchain, persist choice
nukebuild build [targets…] [options]           incremental build (default: all targets)
nukebuild rebuild [targets…] [options]         build ignoring up-to-date state
nukebuild clean [options]                     remove build artifacts, preserve project cache
nukebuild cache {list|get|set|unset|clear}    inspect and manage project cache variables
nukebuild run [target] [-- arg…] [options]    build if needed, then execute
nukebuild targets [options]                   list targets, kinds, dependencies
nukebuild compdb [options]                    write compile_commands.json
nukebuild ide generate {zed|vscode|visualstudio} [--force]
nukebuild doctor [--verbose] [--rediscover]  environment & toolchain diagnostics

options: --config PATH · --profile NAME · --toolchain ID · -j/--jobs N (>= 1)
         --dry-run · --no-color · --verbose · --quiet
```

Exit codes: `0` success · `1` any NukeBuild failure (config, toolchain, compile,
link) · `2` CLI usage error · `130` interrupted. `nukebuild run` forwards the
program's exit code. Argument parsing (argparse) stays separate from engine
logic; commands call into the core and only format output.

## 13. IDE Integration Architecture

`DevelopmentEnvironment` (`nukebuild.ide.base`) is the lifecycle contract
between NukeBuild and IDE integrations. The CLI creates one
`IntegrationRequest` and calls `configure()`. The base class runs the
provider's supported operations in a stable order and returns an aggregate
`EnvironmentConfiguration` containing generated paths and follow-up notes.

- **Operations are independent and optional.** Providers implement build
tasks, IntelliSense and/or native project generation according to their IDE.
- **Task semantics are shared.** `EnvironmentTask` gives VS Code and Zed
consistent NukeBuild labels and commands; each provider serializes them into
its own native format. Visual Studio expresses build actions through MSBuild
NMake properties.
- **Requirements belong to operations.** Operations needing compiler details
call `request.toolchain()` and share its cached validated result.
- **IDE integration does not own compiler activation.** MSVC/SDK environment
construction, GCC/Clang discovery and child-process variables remain in the
Toolchain layer. This keeps the IDE adapter from duplicating toolchain logic.
- **External mechanisms are valid.** Every IDE delegates actual compilation
to the same `nukebuild` CLI; no second build engine is introduced.

Adding an IDE requires a new `DevelopmentEnvironment` subclass and registry
registration; the CLI does not need IDE-specific branches.

## 14. Testing Strategy

Two layers, both mandatory (specification §11):

1. **Unit tests** — model, loader, validation, graph, planner, fingerprints,
   dependency-file parsers, toolchain argument builders, MSVC locator (against a
   synthetic VS directory tree + stub `vswhere`), capability detection (version and
   system includes via stub *and* real compilers), state store, compile database,
   CLI parsing/exit codes (including `-j` validation and run-target errors), IDE
   file generation and merge safety, and packaging metadata (entry points,
   version consistency, `py.typed`).
2. **Integration tests** — a matrix of ten real C++ projects (single-source exe,
   multi-source exe, custom header dirs, preprocessor definitions, Debug/Release,
   static lib + exe, multiple dependent targets, compile-error project, invalid
   config, paths with spaces) driven through the real CLI. Behaviors verified:
   fresh build, unchanged rebuild (zero compile actions), source edit, header
   edit, option change, profile change, missing compiler, failed compile, failed
   link, clean, rebuild, running executables, exit codes, diagnostics. On Linux CI
   these run against real GCC; the simulated-MSVC suite runs the corresponding
   behaviors against stub `cl`/`link`/`lib` programs. A separate real-MSVC
   integration test builds and runs a program on Windows when Visual Studio and
   the Windows SDK are discoverable.

CI (GitHub Actions): Linux — full suite on Python 3.9 and 3.12; Windows — unit +
simulated-MSVC suites plus `nukebuild doctor` against a real VS installation;
package job builds wheel + sdist and smoke-tests the wheel in a clean venv.
Real-MSVC integration has also been validated locally on Windows.

## 15. Decision Log

| # | Decision | Rationale | Alternatives rejected |
| --- | --- | --- | --- |
| D1 | Config file is trusted Python (`build.py`) | Specified; enables real loops/composition; no sandbox claimed | TOML/YAML (no code), exec-in-sandbox (false safety) |
| D2 | Standard library only | Installability, supply-chain safety, spec "avoid unnecessary dependencies" | click/rich (nicer CLI vs. dependency) |
| D3 | src/ layout | Prevents accidental import of the repo instead of the installed package | flat layout |
| D4 | Content hashes (SHA-256) for incremental checks | Correctness over speed; mtime lies across checkouts/clocks | mtime+size (unsafe per spec §4.8) |
| D5 | MSVC deps via `/sourceDependencies` JSON | Locale-independent, machine-readable; `/showIncludes` output is localized | `/showIncludes` parsing only (kept for clang-cl, whose output is not localized) |
| D6 | Profiles express intent, toolchains map to flags | Keeps the model toolchain-independent (spec §7) | raw flag passthrough per profile |
| D7 | Response files for long MSVC command lines | Windows 32 KiB process limit | truncated commands |
| D8 | IDE files merged, never overwritten (unless `--force`) | Spec §8.2 safety requirement | always regenerate |
| D9 | ThreadPoolExecutor for parallel compiles | Subprocesses release the GIL; stdlib-only; simple cancellation semantics | multiprocessing, asyncio (complexity) |
| D10 | Honest support matrix (§2) | Spec forbids claiming untested compatibility | — |
| D11 | Toolchain discovery / capability detection / validation as separate operations | Spec §4 (D): explicit separation; capabilities cached, reported to IDEs and `doctor`, never used to build commands | single "compiler check" blob |
| D12 | Injective object-name flattening (`_`→`__`, `/`→`_`) | Distinct sources must never write the same object file; names stay readable | plain replace (collides: `src/a.cpp` vs `src_a.cpp`) |
| D13 | Project-level `toolchain=` is a requirement (a `ToolchainId` name), never a path; resolution stays local-only in `Build/` | Spec §4 requirement: project config must be shareable between machines | storing a resolved installation path in the project file |
| D14 | MSVC command generation (`/MACHINE:`, VC/SDK library directories) and both IDE generators remain x64-only; `MsvcLocator`'s `arch` parameter is unused by every current caller | Honest support matrix (D10): `MsvcInstallation.arch` reports what was actually selected without claiming non-x64 build support, which would require coordinated changes across `msvc.py`, `clang_cl.py` and both IDE generators | threading `arch` through command generation now, before real-Windows x86/ARM64 validation exists |
| D15 | IDE integrations implement the `DevelopmentEnvironment` base class (operations: build integration, IntelliSense, project integration) and register in `nukebuild.ide.registry`; toolchain requirements are per operation (resolved on demand), not an environment-wide flag | The CLI must stay IDE-agnostic (one contract, registry-driven choices); requirements genuinely differ per operation — task-only generation needs no compiler, diagnostics matching and IntelliSense do — and environments support different, partially overlapping capability sets | keeping per-IDE free functions with CLI-side branching (every new IDE edits the core CLI); a single `generate()` method (conflates independent capabilities); an environment-wide `requires_toolchain` flag (wrong granularity) |

## 16. Implementation Roadmap

Phases 2–12 of the specification are implemented; each phase's completion test
status (the specification states the test, the changelog records the result):

| Phase | Deliverable | Completion test | Status |
| --- | --- | --- | --- |
| 2 | Package foundation | `pip install` (wheel + editable) works; `nukebuild --version/--help` in a clean venv | Done, tested |
| 3 | Public API + config loading | CLI loads a real `build.py` into a validated model, no compiler invoked | Done, tested |
| 4 | Build graph + planner | Multi-target project produces a correctly ordered build plan | Done, tested |
| 5 | Toolchains | MSVC located and invoked (validated against simulated VS in CI; real Windows pending) | Done, simulated-tested |
| 6 | Basic sequential execution | Multi-file C++ app built and run via CLI only | Done, tested (real GCC) |
| 7 | Target types + dependencies | Static library linked into an executable | Done, tested (real GCC + simulated MSVC) |
| 8 | Incremental + parallel | Unchanged rebuild compiles nothing; header edit rebuilds affected TUs | Done, tested |
| 9 | Compiler/platform expansion | GCC/Clang/clang-cl adapters + discovery, documented support levels | Done (GCC tested; others documented as implemented) |
| 10 | IDE integration | All advertised IDE operations invoke the same `nukebuild` build process | Done, structure-tested; live-editor validation pending |
| 11 | Documentation | A newcomer can install, configure and build from the docs alone | Done |
| 12 | Packaging & release | Clean install of the wheel builds the examples without the source repo | Done, tested |

Remaining validation work, explicitly tracked (not hidden):

1. Broader real-Windows MSVC validation across additional Visual Studio versions,
   Windows SDK versions, and supported Windows environments.
2. clang-cl validation against a real LLVM installation.
3. Live-editor validation of the Zed / VS Code / Visual Studio integrations.

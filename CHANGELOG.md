## 0.1.9 — 2026-12-10

- Add `nukebuild docs` with offline HTML generation, built-in developer guides, project-model reference generation, browser/IDE opening, status, and safe cleanup.
- Generate Zed's clangd compilation database and project-local settings under `.zed/`.
- Generate VS Code's compilation database under `.vscode/` and point IntelliSense to it.
- Refresh existing IDE compilation databases from the full project plan during build, rebuild, and run.
- Keep Visual Studio's native `CppProperties.json` integration unchanged.
- Fix Windows batch-launcher execution for compiler probes and build tools by dispatching `.cmd`/`.bat` wrappers through `cmd.exe`; native executables remain direct process launches.
- Make GCC integration tests select GCC explicitly instead of inheriting Windows' MSVC platform default.
- Add MinGW target-aware `.exe`, `.dll`, and `.dll.a` outputs, including GNU import-library generation for shared libraries.
- Make compiler discovery and IDE tests deterministic across Windows runners, with Windows CI as the required platform-specific validation gate.
- Fix GCC/MinGW dependency-file parsing for native Windows backslashes, escaped spaces, and CRLF line continuations so header edits invalidate dependent compilations.
- Give Clang Windows-target builds native `.exe` and `.dll` output suffixes based on `clang++ -dumpmachine`.
- Make compiler-name assertions case-insensitive for Windows executable extensions, and safely quote Windows paths embedded in generated Python test commands.

# Changelog

## 0.1.8 — 2026-12-08

- Renamed the project configuration file from `nukebuild.py` to `build.py` throughout initialization, discovery, examples, templates, tests, and documentation. This prevents the project configuration filename from shadowing the installed `nukebuild` Python package when developers run `python build.py` or import the package from project scripts. The package and CLI names remain `nukebuild`; the package version remains `0.1.8`.

- Rebuilt the `DevelopmentEnvironment` contract as a lifecycle-oriented IDE integration provider.
- Added a shared environment-neutral task model so VS Code and Zed expose consistent NukeBuild task identities and labels while retaining native task-file formats.
- Added a single `configure()` orchestration pass with typed aggregate results and validation of provider return values.
- Routed the CLI integration command through the new lifecycle API.
- Replaced the Visual Studio NMake `.sln`/`.vcxproj` bridge with native Open Folder integration: `CppProperties.json`, `.vs/tasks.vs.json`, and `.vs/launch.vs.json`. Visual Studio now opens the actual project directory and browses its on-disk tree; generated task, IntelliSense, and launch settings invoke NukeBuild rather than defining a parallel build engine.
- Reworked `nukebuild init` into a four-stage setup: project name/location, project template, build toolchain, and IDE integration.
- Added the `empty` template; empty projects are valid configurations and no longer require C++ source files to initialize.
- Added project-local IDE detection for Visual Studio, VS Code and Zed, with detected workspace files ranked as the recommended choice. Generated IDE settings preserve user-owned tasks and configurations during regeneration.
- Added a template registry and the `nukebuild.templates` entry-point group so external packages can contribute project templates without editing NukeBuild core.
- Added `--ide` for non-interactive IDE integration and retained version `0.1.8`.


## 0.1.6 — 2026-12-08

- **Added: CTest-style project testing.** Projects can register tests with
  `Project.test()` using executable targets or external commands, arguments,
  working directories, environment overrides and timeouts.
- **Added: `nukebuild test`.** Runs all or selected registered tests, builds
  executable test targets through the normal incremental pipeline, supports
  listing, dry-run, no-build and stop-on-failure modes, reports failures and
  returns a failing exit code when any test fails.
- **Expanded: CTest-style project testing.** Added test-name and label regex
  filters (`-R`, `-E`, `-L`, `-LE`), bounded parallel execution (`-j`),
  file-based discovery (`Project.discover_tests`), fixture setup/required/cleanup
  stages, and JUnit XML reporting (`--junit`). External-test-only projects are
  now valid without build targets.
- **Improved: test environment isolation.** Per-test working directories and
  environment overrides are applied only to child processes; timeout, startup,
  fixture, and failure outcomes are reported in summaries and JUnit output.
- **Tests:** expanded runner coverage for filtering, labels, parallel discovery,
  fixtures, reports, environment propagation, working directories, timeouts,
  and external-only projects. Version remains **0.1.6**.


## 0.1.5 — 2026-12-08

- **Improved: GCC discovery and persistence.** GCC's `g++` driver is now
  discovered through PATH and conventional MinGW-w64/MSYS2 roots, then cached
  per user for up to 24 hours. The cache is invalidated when the search
  environment changes, the compiler disappears, or `--rediscover` is used.
- **Improved: GCC validation and target reporting.** Validation executes the
  compiler and verifies an archiver (`gcc-ar` preferred, then `ar`). GCC target
  triples, normalized architecture, sysroot and archiver information are
  available to diagnostics; `doctor --verbose` reports the target and archiver.
- **Tests:** added persistent discovery, forced rediscovery, target metadata,
  and archiver validation coverage.

## 0.1.4 — 2026-12-08

- **Improved: LLVM driver discovery.** Clang (`clang++`) and clang-cl are
  discovered through PATH, `LLVMInstallDir`, and conventional Windows LLVM
  installation paths. Resolved paths are stored in per-user GlobalStorage and
  reused only while the compiler exists, the search environment is unchanged,
  and the cache is within its 24-hour lifetime. `--rediscover` bypasses it.
- **Fixed: preserve Clang driver identity.** Discovery no longer resolves
  symbolic links. Clang uses `argv[0]` to distinguish `clang++` from the C
  driver; resolving a `clang++` symlink to a versioned `clang` executable
  caused C++ standard-library linkage to be omitted. A regression test covers
  this behavior.
- **Improved: Clang validation and archiving.** Clang validation executes the
  compiler and verifies an archiver is available; `llvm-ar` is preferred, with
  `ar` as fallback. clang-cl validates compiler execution, checks for a usable
  VC/Windows SDK environment on Windows, and recognizes `.exe` librarian
  companions such as `llvm-lib.exe`.
- **Tests:** added LLVM discovery/cache tests, driver-symlink regression
  coverage, Clang validation tests, and a conditional real-Clang build/run/
  incremental integration test on POSIX hosts.

## 0.1.3 — 2026-12-08

- **Improved: Visual Studio discovery.** Query all installed Visual Studio
  instances through `vswhere`, validate compiler, linker, librarian, VC headers
  and libraries, and fall back to an older valid MSVC toolset when the newest
  directory is incomplete. A Developer Prompt now uses the exact toolset named
  by `VCToolsInstallDir` instead of rescanning the installation and potentially
  selecting a different version.
- **Improved: Windows SDK validation.** Select the newest complete SDK with
  UCRT/shared/UM headers and x64 UCRT/UM libraries; skip incomplete SDK folders.
  Cached discovery results receive the same completeness checks and reject
  implausible future timestamps.
- **Improved: MSVC child-process environment.** Provide the selected VC and SDK
  paths through `INCLUDE`, `LIB`, `PATH`, `VCToolsInstallDir`, `WindowsSdkDir`,
  `WindowsSDKVersion`, `UCRTVersion` and `UniversalCRTSdkDir`, while preserving
  existing PATH entries in stable order. The parent Python process environment
  is not mutated.
- **Improved: `vswhere` parsing.** Enumerate all installed instances, request
  UTF-8 JSON, and report malformed response shapes clearly.
- **Tests:** added regression coverage for exact Developer Prompt selection,
  incomplete toolset/SDK fallback, and the expanded process environment.

## 0.1.2 — 2026-12-07

- **Added: persistent project cache variables.** `Project.cache_variable()`
  stores typed project values outside the installed package, including library
  paths and package/download URLs. Values survive separate CLI invocations,
  can be overridden with `-D NAME[:TYPE]=VALUE`, and can be inspected or
  changed with `nukebuild cache` commands.
- **Added: per-user discovery storage.** MSVC and Windows SDK discovery data
  is reused across projects and NukeBuild invocations, validated before use,
  and refreshed when stale or when `--rediscover` is requested. Data is stored
  in the user's local NukeBuild directory, not in the Python installation.
- **Improved: cache documentation and examples** to distinguish project cache
  variables, incremental build state, and machine-specific discovery data.
- **Version:** package and CLI version updated to 0.1.2.

## 0.1.7 — 2026-12-08

- **Added: `nukebuild init`.** A cross-platform interactive project wizard with
  arrow-key template/toolchain selection, editable project name and destination,
  executable/static-library/shared-library starter templates, and a
  non-interactive mode. Existing non-empty destination directories are
  protected from overwrite.
- **Added: terminal prompt dependency.** `prompt-toolkit` powers portable
  interactive selection and text entry on Windows, Linux and macOS.
- **Tests:** added project-generation, configuration-loading, overwrite-safety,
  CLI parsing and non-interactive initialization coverage. All 286 unit tests
  pass when run as two test groups; the combined invocation exceeds the
  execution window in this environment.

## Unreleased

- Add `nukebuild docs` with offline HTML generation, built-in developer guides, project-model reference generation, browser/IDE opening, status, and safe cleanup.

No public API changes are breaking; the additions below are purely additive
and every existing project continues to work unmodified.

- **Added: persistent typed project cache variables.** Projects can declare
  scalar cache entries with `Project.cache_variable()` and override them with
  CMake-style `-D NAME[:TYPE]=VALUE` definitions. Added `nukebuild cache`
  commands to list/get/set/unset/clear values. Entries are stored atomically in
  `<build_dir>/nukebuild/cache.json`; `clean` preserves cache variables and the
  configured toolchain selection.
- **Added: per-user MSVC discovery cache.** MSVC and Windows SDK discovery
  metadata is persisted outside the installed package, validated before reuse,
  refreshed after 24 hours, and bypassed with `--rediscover`. An active Visual
  Studio Developer Prompt always takes precedence. clang-cl reuses the same
  discovery path.


- **Fixed: platform-independent validation of the project build directory.**
  `Project(build_dir=...)` now rejects absolute, rooted, drive-relative, and
  directory-traversal paths using both POSIX and Windows path semantics,
  regardless of the host operating system. This prevents Windows-style
  paths such as `C:\\Build`, `\\Build`, and `C:Build` from bypassing
  validation on POSIX, and POSIX-style absolute paths from bypassing it on
  Windows. Valid relative paths remain accepted. Added regression tests for
  unsafe path forms and valid relative paths.

- **Fixed: MSVC header-dependency tracking silently recorded no
  dependencies at all.** `parse_source_dependencies()` read a top-level
  `"Includes"` key from MSVC's `/sourceDependencies` JSON output. Real
  `cl.exe` nests this under a top-level `"Data"` object
  (`{"Data": {"Includes": [...], ...}}`); the old code's `dict.get` silently
  returned an empty list for the (always-missing) top-level key, so every
  MSVC compile action was recorded with `"deps": {}` in `state.json` — a
  header could be edited and NukeBuild would report the build as already
  up to date. Discovered during real-Windows/MSVC incremental-build
  validation. As with the `/Fo` defect above, the simulated fixture
  (`tests/msvc_fakes.py`'s stub `cl.exe`) and the existing unit tests for
  this parser independently shared the same wrong assumption about the JSON
  shape, which is why it went uncaught; all three have been fixed together.
  A missing/malformed `"Data"`/`"Includes"` section now raises a clear
  `InternalError` instead of silently parsing to zero dependencies.
- **Fixed: MSVC/clang-cl compilation silently ignored the requested object
  output path.** `MsvcToolchain.compile_command()` and
  `ClangClToolchain.compile_command()` passed `/Fo` and the object path as
  two separate command-line arguments. Real `cl.exe`/`clang-cl` require
  `/Fo<path>` concatenated with no space; given as a separate token, `/Fo`
  is read with no attached path (falling back to the compiler's own default
  object naming next to the source file) and the path token is parsed as an
  unrelated, unrecognized extra source file — `cl.exe` emits warning
  **D9027** ("source file '...' ignored") and the requested output path is
  never honored. Discovered during real-Windows/MSVC validation; the
  simulated fixture suite (`tests/msvc_fakes.py`'s stub `cl.exe`) did not
  catch this because it independently shared the same incorrect assumption
  about `/Fo`'s syntax — both have been fixed together, and regression
  tests now assert the concatenated form explicitly for both toolchains.

- **Added: project-level toolchain requirement.** `Project(toolchain=...)`
  lets a project declare which toolchain it needs (`"msvc"`, `"gcc"`,
  `"clang"` or `"clang-cl"`) directly in `build.py`, so the requirement
  travels with the project instead of relying on every developer passing
  `--toolchain` or on the platform-default heuristic agreeing with intent.
  Validated eagerly at declaration time (an unknown name is a clear
  `ConfigurationError` listing the available toolchains), and re-checked in
  `configuration.validation.validate_project`. `nukebuild doctor` reports it
  under "toolchain requirement". The requirement is never a machine-specific
  path — resolution to an actual local installation still happens the same
  way it always has, and still only ever gets written to the gitignored
  `Build/` directory.
  Precedence (highest to lowest): explicit `--toolchain` flag > a previously
  configured selection where it's still applicable (see below) > the
  project's declared `toolchain=` > the platform default.
- **Fixed: a stored `configure` selection could silently outlive the project
  declaration that produced it.** If `nukebuild configure` resolved its
  toolchain *implicitly* (no `--toolchain` flag — from the project's own
  declaration or the platform default) and the project's `toolchain=` is
  later changed, the old stored selection is now treated as stale and
  re-resolved against the new declaration, rather than silently reused. A
  selection the user *explicitly* chose (`configure --toolchain X`) is
  unaffected by this and keeps being honored, exactly as before, until the
  user reconfigures. `configure.json` gained an `"explicit"` field to make
  this distinction; a `configure.json` from before this change (no such
  field) is treated as implicit, the safer assumption.
- **Added: `MsvcInstallation.arch`.** Discovery results now report the
  architecture actually selected (currently always `"x64"` — NukeBuild does
  not yet generate non-x64 MSVC commands; see `docs/architecture.md`).
  Zero behavior change for existing callers.
- **Fixed: a Developer Prompt architecture mismatch was silently ignored.**
  If NukeBuild is launched from a Visual Studio Developer/Native Tools
  prompt whose `VSCMD_ARG_TGT_ARCH` doesn't match the architecture NukeBuild
  supports, discovery now raises a clear `ToolchainError` explaining the
  mismatch instead of silently proceeding to use a possibly-wrong toolset.
  Behavior is unchanged when the environment variable is absent (e.g.
  vswhere-based discovery, or a non-Windows machine). This does not add
  x86/ARM64 build support — that remains a separate, larger, unimplemented
  item.

## 0.1.1 — 2026-12-03

Hardening and completion pass over 0.1.0 (which was lost to a sandbox
recycle and restored in full). No public API changes.

- **Toolchain operation separation** (specification §4.5): discovery,
  capability detection and validation are now explicitly separated
  operations. New capability API on the toolchain abstraction:
  `compiler_executable` (the compiler driver path, reported to IDEs) and
  `system_include_dirs()` — MSVC reports the constructed VC + Windows SDK
  include directories, GCC/Clang query the driver itself
  (`-E -xc++ -v -`) and parse the `#include <...> search starts here:`
  report (cached per instance).
- **IDE information completeness** (specification §9): the generated VS
  Code `c_cpp_properties.json` now carries `compilerPath` (previously
  missing for MSVC), `cppStandard` (from the project's C++ standard) and,
  for MSVC, `windowsSdkVersion`. `nukebuild doctor --verbose` reports each
  available toolchain's compiler path and system include directories.
- **Fixed**: `nukebuild run <unknown-target>` crashed with a KeyError
  traceback; it is now a clean configuration error listing available
  executables.
- **Fixed**: object file names could collide when distinct source paths
  flattened to the same name (`src/a.cpp` vs `src_a.cpp`). Flattening is
  now an injective escaping (`_` → `__`, `/` → `_`): distinct sources
  always produce distinct object names, and common names stay readable
  (`src/main.cpp` → `src_main.cpp.o`).
- **Fixed**: `-j 0` / negative job counts were silently ignored; they are
  now usage errors (exit code 2).
- **Fixed**: `nukebuild ide generate zed` unnecessarily required a working
  toolchain; Zed tasks only invoke the CLI, so generation now works on
  machines without any compiler installed.
- **Tests**: new coverage for all of the above — run/-j error handling,
  object-name collision safety, system include detection (stub compiler and
  the real system g++), IntelliSense field completeness (GCC and simulated
  MSVC), toolchain-free Zed generation, doctor capability reporting, and
  packaging metadata (entry points, version consistency, `py.typed`).
- **Docs**: toolchain capability separation, system include directories,
  LSP/clangd integration notes, and the new IntelliSense fields are
  documented in `docs/toolchains.md`, `docs/ide-integration.md` and
  `docs/cli.md`.
- **Fixed (display, cross-platform)**: plan descriptions and console
  progress lines rendered project paths with the native path separator, so
  Windows printed `src\core.cpp` while POSIX printed `src/core.cpp`. All
  human-facing paths now use forward slashes on every platform
  (`planner/plan.py::_display`), matching the convention of Ninja/CMake.
  `compile_commands.json` output paths are unchanged.
- **Tests (Windows compatibility of the suite itself)**: the simulated
  toolchain fixtures wrote POSIX shebang scripts under names such as
  `cl.exe`/`vswhere.exe`, which Windows' CreateProcess cannot execute
  (`WinError 216`, ERROR_EXE_MACHINE_TYPE_MISMATCH), and several tests
  asserted POSIX path literals (`/proj/src/main.cpp`) against
  `str(Path(...))`, which renders backslashes on Windows. The suite now
  ships a shared `write_stub` helper (shebang script on POSIX, batch
  launcher + implementation script on Windows) and derives expected argv
  entries from the same `Path` objects the production code renders. Test
  expectations are unchanged on POSIX; no assertions were weakened and no
  tests were skipped to obtain a pass.

## 0.1.0 — 2026-12-03

First alpha release. Phases 2–12 of the roadmap (docs/architecture.md)
implemented:

- **Configuration**: `build.py` Python build files using the public
  `Project` API — executables, static and shared libraries, target
  dependencies, include directories, preprocessor definitions, C++
  standards, extra compiler/linker options, Debug/Release + custom
  profiles with per-target overrides; aggregated validation with clear
  errors (file + line where possible).
- **CLI**: `build`, `rebuild`, `clean`, `run`, `targets`, `configure`,
  `compdb`, `ide generate {zed,vscode,visualstudio}`, `doctor`; stable
  exit codes; verbatim compiler diagnostics.
- **Toolchains**: GCC (supported & tested), MSVC with vswhere-based
  discovery and constructed INCLUDE/LIB environments (supported,
  simulated-tested), Clang and clang-cl (implemented, not tested);
  response files for long MSVC command lines.
- **Build engine**: deterministic dependency-ordered planning; parallel
  execution (`-j`) with exact ordering; content-hash incremental builds
  (source, headers via compiler-reported dependencies, flags, toolchain
  identity); atomic persistent state; safe `clean` limited to the managed
  directory.
- **Integration**: `compile_commands.json` generated from the real build
  commands; Zed tasks; VS Code tasks with toolchain-matched problem
  matchers + IntelliSense configuration; Visual Studio NMake-style
  solution/project bridge delegating to the CLI.
- **Quality**: 200+ unit and integration tests (real GCC + simulated MSVC
  suites), typed package, zero runtime dependencies.

### Known limitations

- MSVC and clang-cl have not been validated on a real Windows/Visual
  Studio installation (simulated coverage only) — roadmap item.
- Editor integrations generate documented formats but are not validated
  inside live editors.
- Windows SDK version selection picks the newest installed; per-version
  pinning is not configurable yet.
- The Visual Studio bridge links against console-subsystem executables;
  GUI-subsystem projects must pass linker options explicitly.
- No precompiled headers, resource compilation, or custom build steps yet.

# Toolchains

NukeBuild supports one toolchain abstraction with four adapters. Support
levels are stated honestly — they are not all the same:

| Toolchain | Platform | Support level |
| --- | --- | --- |
| GCC (`g++`) | Linux (Windows possible) | **Supported & tested** — the full pipeline (build, run, incremental, parallel, libraries, compilation database, system-include detection) is covered by automated tests run against a real compiler |
| MSVC (`cl.exe`/`lib.exe`/`link.exe`) | Windows | **Supported (simulated)** — discovery, capability detection, argument generation, execution and incremental behavior are covered by tests against faithful stub tools over a synthetic Visual Studio layout; validation on a real Windows machine is a roadmap item |
| Clang (`clang++`) | Linux/macOS and compatible environments | **Implemented; real Linux build/run/incremental validation added** — shares the POSIX adapter with GCC |
| clang-cl | Windows | **Implemented, Windows validation pending** — MSVC-style flags through the clang-cl driver; requires a usable VC + Windows SDK environment for Windows builds |

Per the project rules, nothing is claimed "supported" that has not been
tested on the relevant platform.

## Three separated operations

The toolchain layer deliberately separates (per the specification):

1. **Discovery** — locating an installation: `MsvcLocator` (vswhere /
   developer prompt / toolset directories) for MSVC, PATH lookup
   (`shutil.which`) for GCC and cached LLVM-driver discovery for Clang/
   clang-cl. LLVM lookup also checks `LLVMInstallDir` and conventional Windows
   installation paths. Discovery never runs the compiler.
2. **Capability detection** — learning what the discovered compiler is and
   provides, queried on demand and cached per toolchain instance:
   - `version_string` — the compiler version (toolset version for MSVC,
     `--version` output for GCC/Clang); participates in incremental
     fingerprints, so a toolchain upgrade triggers a rebuild.
   - `compiler_executable` — the compiler driver path; reported to IDEs
     (IntelliSense `compilerPath`) and `doctor`.
   - `system_include_dirs()` — the directories the compiler searches for
     system headers by default: MSVC reports exactly the constructed
     VC + Windows SDK include directories; GCC/Clang are *asked* by running
     `<compiler> -E -xc++ -v -` and parsing the driver's own
     `#include <...> search starts here:` report (the same source of truth
     clangd uses).
3. **Validation** — `validate()` proving the located tools exist and the
   toolchain can run builds.

`nukebuild doctor --verbose` shows all three layers per toolchain:
availability with the reason, the compiler executable, and the system
include directories.

System include directories are used for **IDE integration and diagnostics
only** — never appended to build commands, which already imply them.

## Toolchain selection

Resolution order:

1. `--toolchain ID` on the command line.
2. The selection stored by `nukebuild configure` (in
   `Build/nukebuild/configure.json`) — but only if it is still applicable
   (see below).
3. The project's declared requirement, `Project(toolchain="...")` in
   `build.py` (optional; a `ToolchainId` name, never a path, so the
   project stays shareable between machines — resolution to an actual local
   installation stays local-only, in `Build/`).
4. The platform default: MSVC on Windows, otherwise the first available of
   GCC/Clang.

A `configure.json` selection is "still applicable" unless **all** of the
following hold: it was resolved *implicitly* (no `--toolchain` flag was
passed to `configure`), the project currently declares a `toolchain=`
requirement, and that requirement differs from what's stored. In that case
the stored selection is stale — it only ever reflected the project's old
declaration or the platform default — and is re-resolved against the
project's current requirement instead of being silently reused. A selection
the user *explicitly* chose (`configure --toolchain X`) is never treated as
stale this way; it stays in force until the user reconfigures, exactly like
an explicit `--toolchain` flag would.

`nukebuild doctor` prints every toolchain with availability and the exact
reason when unavailable, plus the project's declared requirement (or "none
(platform default)").

## MSVC on Windows

- **Discovery** uses supported mechanisms only:
  1. If the environment was initialized by a VS developer prompt
     (`VCToolsInstallDir` is set), that exact toolset directory is used; the
     locator does not silently substitute another installed version.
  2. Otherwise `vswhere.exe` — the official Visual Studio setup query
     tool — enumerates all installations with the C++ workload
     (`Microsoft.VisualStudio.Component.VC.Tools.x86.x64`). The newest
     complete toolset is selected; an incomplete newer directory is skipped
     in favor of an older valid toolset.
- **Persistent discovery cache:** outside a Developer Prompt, the selected MSVC
  installation and Windows SDK are cached per user outside the Python package.
  The cache is reused for up to 24 hours only while its compiler, linker,
  librarian, VC headers/libraries, SDK headers/libraries and root paths remain
  valid. `--rediscover` bypasses and refreshes
  it. An active Developer Prompt always takes precedence and is never replaced
  by the cached machine-wide selection.
- **`cl.exe` is never assumed to be on PATH.**
- The architecture actually selected is reported on `MsvcInstallation.arch`
  (currently always `"x64"` — command generation and the SDK/VC library
  directories are x64-only; see D14 in `docs/architecture.md`). If a VS
  Developer/Native Tools prompt's `VSCMD_ARG_TGT_ARCH` disagrees with this
  (e.g. an x86 prompt), discovery raises a clear error rather than silently
  using the wrong toolset.
- The newest complete Windows 10/11 SDK under `Windows Kits/10` is selected;
  incomplete SDK folders are skipped. `INCLUDE`, `LIB`, `PATH` and the core
  VC/SDK environment variables are **constructed** for every child process —
  NukeBuild works from cmd, PowerShell or any other shell without running
  `vcvars` first. Existing PATH entries are retained, and the parent Python
  process environment is never modified.
- Header dependencies come from `/sourceDependencies` (machine-readable,
  locale-independent JSON) — **not** from parsing localized `/showIncludes`
  output.
- Long command lines are delivered through response files (`@file`) inside
  the managed build directory, safely under the Windows process limit; the
  recorded command (state, compilation database) always contains the
  expanded, real arguments.
- Shared libraries produce import libraries (`.lib` next to the `.dll` in
  `lib/`), and dependents link the import library, exactly like a Visual
  Studio project.
- Executables and shared libraries link the standard Windows default
  libraries (`kernel32.lib` … `odbccp32.lib`), matching VS project defaults,
  with `/SUBSYSTEM:CONSOLE`; GUI-subsystem projects pass their own
  `link_options` (documented escape hatch).

Known limitation (documented, not hidden): the MSVC adapter's *real
Windows* validation is pending; the simulated suite covers discovery
(vswhere, toolset selection, SDK selection), environment construction,
argument generation, response files, execution, failure mapping and
incremental invalidation end to end.

## Clang-CL on Windows

- `clang-cl` is discovered on PATH, under `LLVMInstallDir`, or in the
  conventional `Program Files/LLVM/bin` location. Its path is cached per user
  using the same invalidation rules as Clang; `--rediscover` refreshes it.
- It uses MSVC-compatible compiler arguments and prefers `llvm-lib` for
  static-library creation, falling back to the selected MSVC `lib.exe`.
  Executable and shared-library linking is still driven by `clang-cl`.
- On Windows, a compiler executable alone is not considered a complete
  toolchain: validation requires VC/Windows SDK `INCLUDE` and `LIB` values,
  either constructed by NukeBuild's MSVC discovery or inherited from an
  already configured Developer Prompt.
- Windows SDK and VC include directories are exposed to IDE integration.
  Full real-Windows clang-cl compile/link validation remains pending.

## GCC / Clang (POSIX-style)

- GCC is discovered on PATH (`g++`), with additional MinGW-w64/MSYS2 lookup
  under `MINGW_HOME`, `MINGW_ROOT`, `MINGW_PREFIX`, `MSYS2_ROOT` and
  `MSYS2_HOME`. Clang is discovered on PATH (`clang++`) or under
  `LLVMInstallDir` / the conventional Windows LLVM installation path; an
  explicit compiler path can be given when constructing an adapter
  programmatically.
- GCC and Clang driver paths are cached per user for up to 24 hours. Each cache
  is reused only while the compiler still exists and its relevant search
  environment is unchanged. `--rediscover` bypasses and refreshes the cache.
- GCC reports its target triple (`-dumpmachine`), normalized architecture,
  optional sysroot (`-print-sysroot`) and selected archiver. `gcc-ar` is
  preferred for LTO-aware archives, with `ar` as the fallback. Validation
  executes the compiler and checks that an archiver is available.
- For MinGW-w64/MSYS2 Windows targets, output naming follows the compiler's
  target triple: executables use `.exe`, shared libraries use `.dll`, and
  shared-library consumers link the generated `.dll.a` import archive. The
  shared-library link step asks GNU ld to emit that import archive alongside
  the DLL. Real Windows MinGW execution remains subject to Windows CI
  validation; these target-specific paths are covered by unit tests.
- The original driver name is preserved even when `clang++` is a symbolic link
  to a versioned Clang binary. This matters because Clang selects C++ driver
  behavior from `argv[0]`; resolving the link can silently drop C++ standard
  library linkage.
- Clang prefers the LLVM archiver (`llvm-ar`) next to the compiler or on PATH,
  then falls back to the platform `ar`. Validation checks that the compiler
  executes and that an archiver is available.
- On Windows targets, Clang selects `.exe` and `.dll` output suffixes from its
  `-dumpmachine` target triple. GCC/Clang depfile parsing preserves native
  Windows path separators and handles escaped spaces plus LF/CRLF line
  continuations, so header content changes participate in incremental rebuilds.
- Header dependencies via `-MMD -MF` depfiles.
- Shared libraries are linked as full paths; executables that link sibling
  shared libraries get `-Wl,-rpath,$ORIGIN` so they find them at runtime
  without `LD_LIBRARY_PATH`.
- `debug_runtime` (MSVC's `/MDd`) has no GCC/Clang equivalent and is
  deliberately ignored — mapped to nothing rather than to something
  unrelated.

## Profiles map to flags

| Intent | MSVC | GCC/Clang |
| --- | --- | --- |
| `optimization="none"` | `/Od` | `-O0` |
| `optimization="speed"` | `/O2` | `-O2` |
| `optimization="size"` | `/O1` | `-Os` |
| `debug_info` | `/Zi /FS` | `-g` |
| `debug_runtime` | `/MDd` vs `/MD` | *(ignored, documented)* |
| C++ standard | `/std:c++14/17/20/latest` | `-std=c++14/17/20/23/latest` |

# NukeBuild External Validation Kit

This is an **external test workspace** for an installed `nukebuild` package. It does not contain or modify the NukeBuild package source, and it does not require cloning the NukeBuild repository.

## Requirements

- Python 3.9+
- NukeBuild installed in the Python environment used to run the tests (`python -m pip install --upgrade nukebuild`)
- A C/C++ compiler for real build tests. Tests for unavailable toolchains are reported as skipped.

> Run commands with the same `python` that owns the installed `nukebuild` command. The runner resolves the console entry point from that Python installation first, then uses a safe import fallback. This avoids a mismatched `pip`/`nukebuild` installation and prevents a project `nukebuild.py` from shadowing the installed package.

## Run

From this directory:

```powershell
python run_validation.py
```

On Windows, the additional PowerShell audit records MSVC, LLVM, MinGW-w64 and MSYS2 command locations and versions before running the toolchain section:

```powershell
.\run_windows_toolchain_audit.ps1
```

Or run a focused section:

```powershell
python run_validation.py --section environment
python run_validation.py --section build
python run_validation.py --section cache
python run_validation.py --section tests
python run_validation.py --section toolchains
```

Build outputs are written only inside each test project's `Build/` directory. The validation report and isolated toolchain-discovery cache are stored in this kit. It does not clean user projects or modify the installed NukeBuild package.

## What is covered

| Area | Workspace test | Notes |
|---|---|---|
| Package / CLI | version, help, doctor | Checks the installed package and command surface |
| GCC / MinGW / MSYS2 | doctor + compiler identity probes | Windows-specific checks are conditional on the host environment |
| MSVC | doctor + configure/build attempt | Real MSVC validation only runs on Windows with a usable installation |
| Clang / Clang-CL | doctor + configure/build attempt | Clang-CL needs a valid MSVC/Windows SDK environment |
| C and C++ | NukeBuild C++ projects plus a direct GCC C-driver smoke probe | NukeBuild 0.1.6 does not expose a first-class C target API; the direct C probe tests the installed GCC driver only, not NukeBuild C support |
| Static / shared libraries | library + executable project | Shared-library runtime behavior is platform-sensitive |
| Debug / Release | profile project | Builds both configurations |
| Cache | STRING / PATH / BOOL, set/get/list/unset/clear | Checks persistence across separate CLI processes |
| Incremental / parallel | repeated build and multi-source project | Checks no-op rebuild and `-j` execution path |
| Test runner | labels, regex include/exclude, parallel execution, fixtures, discovery, JUnit | Uses Python test commands so it does not need another C++ test framework |
| Failure handling | deliberately failing build and invalid config | Expected failures are asserted by the runner |
| Paths with spaces | project directory includes spaces | Exercises path handling |
| Cross compilation | documented manual probe | Requires a separately installed cross compiler/sysroot and is not guessed automatically |
| macOS | host-dependent | Run the same kit on macOS to validate the native Clang toolchain |

## Important interpretation

A passing run validates only the host and toolchains actually available on that machine. For example, running this on Linux does **not** validate MSVC, MinGW-w64, or MSYS2. The report marks unavailable toolchains as `SKIP`, not `PASS`.

The package manager / package downloading / dependency resolution items in the roadmap are intentionally marked `NOT IMPLEMENTED` because they are future NukeBuild features, not current build-environment tests. The first-class C target pipeline and cross-compilation orchestration are also not claimed as supported by this kit.

## Suggested platform matrix

Run this workspace independently on:

1. Windows PowerShell with Visual Studio Build Tools / MSVC.
2. Windows PowerShell with LLVM Clang and, separately, LLVM `clang-cl`.
3. Windows with MinGW-w64.
4. Windows with MSYS2 (MinGW UCRT64 or MINGW64 environment).
5. Linux with GCC.
6. Linux with Clang.
7. macOS with Apple Clang.

Do not treat a single host run as cross-platform certification.

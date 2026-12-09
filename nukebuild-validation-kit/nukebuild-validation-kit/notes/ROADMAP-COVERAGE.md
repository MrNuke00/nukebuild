# Roadmap coverage and current limits

This external kit turns the 0.1.6 roadmap into repeatable checks where the current public API permits it.

## Automated in this kit

- Installed package and CLI smoke checks.
- `doctor --verbose --rediscover` environment inventory.
- Real compile/link projects: single source, multiple sources, static library, shared library, dependent executable.
- Debug and Release profile builds.
- Build failure and invalid configuration negative tests.
- Path containing spaces.
- Incremental rebuild and parallel build invocation.
- Project cache STRING/PATH/BOOL operations across separate CLI processes.
- Project test registration, labels, regex inclusion/exclusion, parallel execution, fixtures (including cleanup after failure), file discovery, and JUnit XML.
- Per-toolchain configure/build probes for gcc, clang, msvc and clang-cl; unavailable toolchains are skipped. GCC C-driver smoke compile and tool identity/target-triple probes are recorded separately from NukeBuild target support.

## Manual / matrix-only checks

- MinGW-w64 and MSYS2 are currently exercised through the GCC adapter (not separate NukeBuild Toolchain IDs); run on Windows installations that actually provide those environments. Capture `gcc -dumpmachine`, `gcc --version`, `g++ --version`, `ld --version`, `ar --version`, and `ranlib --version`, then run this kit.
- Cross compilation requires a real cross compiler and sysroot. Set up a separate probe project with the correct target/sysroot flags and verify the produced binary format/architecture with the platform's inspection tools. This kit does not guess target flags or install a cross toolchain.
- MSVC and Clang-CL need Windows + Visual Studio C++ tools + Windows SDK. A Linux run cannot validate them.
- macOS requires a native macOS run; a Linux/Windows run cannot certify Apple Clang or SDK behavior.
- Cache persistence across reboot is a manual test: run the cache section, reboot, then run `python run_validation.py --section cache` again. The kit isolates `NUKEBUILD_HOME` within itself, so its own discovery cache is retained between runs.
- Toolchain switching is exercised by sequential explicit `--toolchain` probes, but full switching across multiple real installations should be run on a host that has those toolchains installed.

## Not yet implemented in NukeBuild 0.1.6

- Package definition/discovery/download/version resolution/dependency resolution/package linking as a package manager.
- A complete first-class C language target pipeline (the current documented public API is C++ target factories).
- Full cross-compilation orchestration and platform SDK management.

# Testing Strategy

The specification's rule: *never declare a feature complete merely
because its code exists — it must have an appropriate test.* NukeBuild's
suite has two layers, both mandatory. The suite includes unit, integration, simulated-toolchain, and real-environment checks.

## Unit tests (`tests/unit/`)

| Area | File | Coverage |
| --- | --- | --- |
| Public API + model | `test_model.py` | declaration validation, glob resolution, profile merging, defaults, build-dir safety, collision-safe object naming |
| Config loading | `test_loader.py` | discovery walk-up, explicit paths, syntax/runtime errors with file+line, single-Project rule, no `sys.path` pollution, aggregate validation |
| Validation audit | `test_validation.py` | every invalid-model category, aggregated reporting |
| Build graph | `test_graph.py` | ordering, determinism, cycles with exact path, missing deps, parallel stages |
| Planner | `test_planner.py` | plan structure, dependency order, output layout, profile settings flowing into commands, plan inspection |
| MSVC discovery + args | `test_msvc.py` | vswhere-based discovery against a synthetic VS tree, toolset/SDK selection, developer-prompt env, argument generation, response files, capability detection (compiler path, system includes), stub invocation |
| GCC/Clang adapters | `test_posix_toolchains.py` | command generation, version detection, system include detection (stub driver and the **real system g++**), error paths |
| clang-cl adapter | `test_clang_cl.py` | MSVC-style flags, linker forwarding, suffixes, capability reporting, environment fallback |
| Registry | `test_registry.py` | probing, resolution, platform defaults, error quality |
| Dependency parsers | `test_dependency_parsers.py` | depfile escapes/continuations/Windows colons, `/sourceDependencies` JSON, `/showIncludes` |
| Compilation database + IDE files | `test_ide_generation.py` | actual-command entries, task generation, merge safety, `--force` semantics, IntelliSense completeness (`compilerPath`, `cppStandard`, `windowsSdkVersion` — GCC and simulated MSVC), toolchain-free Zed generation, VS bridge contents |
| CLI | `test_cli.py` | parsing, exit codes (incl. `-j` validation, unknown run targets), output, `python -m nukebuild` |
| configure / doctor | `test_configure_doctor.py` | configure storage, doctor reports incl. verbose capability detail |
| Packaging | `test_packaging.py` | installed entry points resolve, version consistency, public API surface, `py.typed` ships |

### Project test runner (`tests/unit/test_testing.py`)

The public `Project.test()` API and `nukebuild test` command are checked for
registration, external commands, target-backed commands, environment and
working-directory isolation, timeouts, exit-code propagation, regular-expression
selection (`-R` / `-E`), label selection (`-L` / `-LE`), parallel execution,
fixture setup/required/cleanup ordering, file-based test discovery, and JUnit XML
reports (`--junit`). External-test-only projects are valid and do not need a
compile target.

## Integration tests (`tests/integration/`)

Real compiler, real filesystem, driven through the real CLI:

- `test_real_builds.py` — the specification's behavior matrix against real
  **GCC**: fresh build, unchanged no-op rebuild, source/header/option/profile
  changes, compile failures with verbatim diagnostics, link failures,
  clean safety, rebuild, running executables, exit codes, paths with
  spaces, and the shipped example project.
- `test_libraries.py` — static libraries linked into executables, shared
  libraries with runtime discovery (`$ORIGIN` rpath), multi-target
  dependency ordering, per-target rebuilds.
- `test_parallel_and_state.py` — parallel builds (ordering, job limits,
  failure handling, recovery), corrupt/missing state recovery, deleted
  outputs, per-profile state, dry runs.
- `test_msvc_simulated.py` — the **complete MSVC pipeline in simulation**:
  vswhere discovery → environment construction → compile with
  `/sourceDependencies` → archive → link (import libraries) → incremental
  invalidation → failure reporting, against faithful stub `cl`/`lib`/`link`
  programs (see `tests/msvc_fakes.py`).

## The ten mandatory test projects (specification §11)

1. Single-source executable — `test_real_builds.py` + `examples/01-hello`
2. Multi-source executable — `MULTI_CONFIG` in `test_real_builds.py` + `examples/02-multi-source`
3. Custom header directories — same (`include/`)
4. Preprocessor definitions — same (`APP_NAME=...`)
5. Debug and Release configurations — same (profile tests) + `examples/04-debug-release`
6. Static library linked into an executable — `test_libraries.py` + `examples/03-static-library`
7. Multiple dependent targets — `test_libraries.py` (core→plugin→app)
8. Project with compiler errors — `test_real_builds.py` (failure class)
9. Project with invalid configuration — `test_real_builds.py` + unit suite
10. Paths containing spaces — `test_real_builds.py` (`TestPathsContainingSpaces`)

## Environmental independence

- Environment-sensitive tests verify that per-test environment variables and
  working directories are applied to child processes without mutating the
  NukeBuild parent process.
- Toolchain discovery and capability tests use synthetic installations and
  controlled PATH values where possible; real compiler checks are guarded by
  explicit availability checks.

- GCC-dependent tests carry an explicit availability check
  (`tests/conftest.py`) and **skip with a reason** where no compiler exists —
  no accidental environment dependence, no false failures on Windows runners.
- The simulated-MSVC suite runs on any OS with Python — no Windows required.
- Everything runs offline in seconds; the stub tools are Python scripts.

## Honest boundaries

- MSVC and clang-cl correctness is **simulated**, not validated on real
  installs (see [toolchains.md](toolchains.md)).
- IDE file *contents* are tested (structure, merging, safety, completeness);
  their behavior inside live Zed/VS Code/Visual Studio is not — the formats
  are documented ones, and the limitations are stated in
  [ide-integration.md](ide-integration.md).

## Running the suite

```text
pip install -e .[dev]
pytest
```

## Packaging validation

CI (`.github/workflows/ci.yml`) builds the wheel + sdist on every push and
smoke-tests the wheel in a clean venv; the `package` job uploads the
distributions. Locally, `tests/unit/test_packaging.py` validates the
installed surface (entry points, version, `py.typed`).

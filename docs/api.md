# NukeBuild Configuration API

The configuration file is named `build.py` and lives in your project
root (the CLI discovers it by walking up from the current directory; pass
`--config PATH` to point elsewhere). It is **trusted Python code executed
by NukeBuild** — no sandbox is claimed, and none is pretended.

Inside the file you use exactly one public class:

```python
from nukebuild import Project
```

## `Project(...)`

```python
Project(
    name,                     # required: letters/digits/underscore/dash
    *,
    version="1.0.0",          # informational
    default_profile="debug", # any defined profile (see below)
    build_dir="Build",       # managed output root (relative, inside the project)
    cpp_standard=None,        # default C++ standard for all targets
    toolchain=None,           # declared toolchain requirement (see below)
)
```

- `build_dir` must be a relative path without `..` — everything NukeBuild
  writes lives under `<build_dir>/nukebuild/`, and `clean` deletes only
  that directory.
- The project defines two profiles by default: `debug` (no optimization,
  debug info, debug runtime) and `release` (speed optimization). Both can be
  overridden.
- `toolchain` optionally declares which toolchain the project requires:
  `"msvc"`, `"gcc"`, `"clang"` or `"clang-cl"`. The default, `None`, leaves
  selection entirely to `--toolchain`, a previously configured selection, or
  the platform default — identical to every project written before this
  parameter existed. An unrecognized name raises `ConfigurationError`
  immediately (at `Project(...)` construction, before anything is built),
  naming the available toolchains. This is a *requirement*, not a path: it
  names a toolchain by its `ToolchainId`, never a machine-specific
  installation — the project file stays identical and shareable between
  developers regardless of what's actually installed where; resolving the
  name to a local installation happens the same way it always has (see
  `docs/toolchains.md` for the full precedence and staleness rules).

  ```python
  project = Project("MyGame", toolchain="msvc")
  ```

## Targets

All target factories share the same keyword-only parameters:

```python
project.executable(name, ...)        # -> bin/<name>[.exe]
project.static_library(name, ...)    # -> lib/<name>.a | .lib
project.shared_library(name, ...)    # -> bin/<name>.so | .dll
```

| Parameter | Type | Meaning |
| --- | --- | --- |
| `sources` | list of str/Path (required) | source files or glob patterns (`*`, `**`, `?`, `[...]`) resolved relative to the config file's directory; patterns that match nothing are errors |
| `include_dirs` | list | include directories (must exist) |
| `defines` | list of `NAME` / `NAME=value` | preprocessor definitions |
| `compile_options` | list | extra compiler flags, passed through verbatim (toolchain-specific escape hatch) |
| `link_options` | list | extra linker flags, passed through verbatim |
| `depends` | list of target names | target dependencies; only libraries can be depended upon |
| `cpp_standard` | `"14"`, `"17"`, `"20"`, `"23"`, `"latest"` | C++ standard for this target |
| `profiles` | `{name: {...}}` | per-target overrides per profile (below) |

Per-target profile overrides (keys: `defines`, `compile_options`,
`link_options`):

```python
project.executable(
    "app", sources=["src/*.cpp"],
    profiles={"release": {"defines": ["APP_FAST=1"]}},
)
```

Methods return the `Project`, so calls chain.

## Profiles

```python
project.profile(
    name,                     # new name, or "debug"/"release" to override
    *,
    optimization=None,       # "none" | "speed" | "size" (None keeps current)
    debug_info=None,          # bool (None keeps current)
    debug_runtime=None,       # bool: MSVC /MDd vs /MD (None keeps current)
    defines=(),
    compile_options=(),
    link_options=(),
)
```

Profiles express *intent*; the toolchain maps intent to flags
(`/O2` vs `-O2`, `/Zi` vs `-g`). New profiles get sensible defaults
(no forced optimization, debug info on). `debug_runtime` has no GCC/Clang
equivalent and is ignored there — deliberately, not silently mapped to
something unrelated.

Effective values for a compile are, in order: target options → profile
options → per-target profile override. The same override order applies to
defines and link options.

## Persistent cache variables

Use `project.cache_variable()` for project settings that should survive separate
NukeBuild invocations. Cache variables are stored in
`<build_dir>/nukebuild/cache.json`, not in the installed Python package.

```python
from pathlib import Path
from nukebuild import Project

project = Project("MyGame")
sdl_root = project.cache_variable(
    "SDL_ROOT",
    default="",
    type="PATH",
    help="Root directory of the SDL installation",
)

if sdl_root:
    project.executable(
        "game",
        sources=["Source/*.cpp"],
        include_dirs=[Path(sdl_root) / "include"],
    )
```

Cache variables can also retain a package archive URL or a project-specific
library location. Use `STRING` for URLs and `PATH`/`FILEPATH` for local paths:

```python
archive_url = project.cache_variable(
    "ENGINE_PACKAGE_URL",
    default="https://example.org/packages/engine-1.0.zip",
    type="STRING",
    help="Package archive to fetch for this project",
)
engine_root = project.cache_variable(
    "ENGINE_ROOT", default="", type="PATH",
    help="Local extracted package directory",
)
```

The cache only stores and returns these values; it does not download or install
the package. Package acquisition remains an explicit build/configuration step.

Supported declared types are `BOOL`, `FILEPATH`, `PATH`, `STRING`, and
`INTERNAL`. `BOOL` values are returned as Python `bool`; other values are
returned as strings. A cached value takes precedence over the API default. The
default is written only when the variable does not already exist. An untyped
command-line `-D NAME=VALUE` is initially `UNINITIALIZED` and adopts the type
declared by `cache_variable()`.

Use `-D` to set or override a value during configuration/build:

```text
nukebuild configure -D SDL_ROOT:PATH=C:/Libraries/SDL
nukebuild build -D ENABLE_AUDIO:BOOL=ON
```

Inspect and manage values with `nukebuild cache list`, `get`, `set`, `unset`,
and `clear`. `nukebuild clean` preserves project cache variables and the
configured toolchain selection; use `nukebuild cache clear` to remove cache
variables explicitly. Keep the project's `build_dir` (default `Build/`) out of
version control so machine-specific cache paths are not committed.

## Defaults

```python
project.set_default_target("app")   # what `nukebuild run` executes
```

Without an explicit default target, `run` picks the first executable
defined. `nukebuild build` with no target names builds **every** target in
dependency order; passing an unknown name to `run` is a clean error that
lists the available executables.

## Validation

The full audit runs at load time and reports **every** problem at once:

- target names: `[A-Za-z_][A-Za-z0-9_-]*`, unique
- dependencies must exist and be libraries; no self-dependencies; cycles
  are detected with the exact cycle path
- sources must exist; glob patterns must match at least one file
- defines must be `NAME` or `NAME=value`
- `build_dir` must stay inside the project
- referenced profiles (default, overrides) must exist

Errors from your own configuration code are reported with the config
file's line number where possible.

## Output naming

Objects are named after the project-relative source path with an injective
escaping (`_` → `__`, `/` → `_`), so distinct sources never collide:
`src/main.cpp` → `src_main.cpp.o`, `src/a.cpp` → `src_a.cpp.o`,
`src_a.cpp` → `src__a.cpp.o`.

## Full example

```python
from nukebuild import Project

project = Project("Demo", version="0.3.0", default_profile="debug")

project.profile("release", defines=["NDEBUG"])
project.profile("san", compile_options=["-fsanitize=address", "-fno-omit-frame-pointer"])

project.static_library(
    "core",
    sources=["src/core/**/*.cpp"],
    include_dirs=["include"],
    defines=["CORE_VERSION=3"],
)

project.shared_library(
    "plugin",
    sources=["plugins/first/*.cpp"],
    include_dirs=["include"],
    depends=["core"],
)

project.executable(
    "demo",
    sources=["src/main.cpp"],
    include_dirs=["include"],
    depends=["core", "plugin"],
    cpp_standard="20",
    profiles={"release": {"defines": ["DEMO_FAST=1"]}},
)

project.set_default_target("demo")
```

Build the `san` profile with `nukebuild build --profile san`.


## Project tests

Register tests with `Project.test`, similar to CMake's `add_test`:

```python
project.executable("unit_tests", sources=["Tests/*.cpp"])
project.test(
    "unit",
    command="unit_tests",
    args=["--verbose"],
    working_directory="Tests",
    timeout=30,
    environment={"TEST_MODE": "fast"},
)
```

When `command` is the name of an executable target, `nukebuild test` builds
that target and runs its output. A command sequence can instead name an
external program, for example `command=["python", "-m", "pytest"]`. A project
may contain external tests without defining build targets. Relative working
directories are resolved from the directory containing `build.py`.

Tests accept `labels`, `fixtures_setup`, `fixtures_required`, and
`fixtures_cleanup`. Fixture setup tests run before tests requiring that fixture;
cleanup tests run after the consumers. Example:

```python
project.test("prepare_db", command="scripts/prepare_db.py", fixtures_setup=["database"])
project.test("db_integration", command="tests/db_tests.py", labels=["integration"], fixtures_required=["database"])
project.test("drop_db", command="scripts/drop_db.py", fixtures_cleanup=["database"])
```

File-based discovery is available through `Project.discover_tests`. Each match
becomes a separate test; command tokens may use `{test}` for the absolute file
path and `{test_name}` for the generated test name:

```python
project.discover_tests(
    command=["python", "-m", "pytest", "{test}"],
    pattern="test_*.py",
    working_directory="Tests/Python",
    labels=["python", "unit"],
)
```

`nukebuild test` supports CTest-style filters and execution options:

- `-R REGEX` / `-E REGEX`: include / exclude test names.
- `-L REGEX` / `-LE REGEX`: include / exclude tests by labels.
- `-j N`: maximum parallel test processes.
- `--stop-on-failure`: stop scheduling further tests after a failure (fixture cleanup still runs).
- `--junit PATH`: write a JUnit XML report.
- `--list`, `--no-build`, and `--dry-run` are also supported.

Tests run in parallel by default, bounded by the selected job count. Fixture
setup and cleanup stages are serialized around their dependent tests.

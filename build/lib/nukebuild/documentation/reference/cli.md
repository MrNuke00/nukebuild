# NukeBuild CLI Reference

`nukebuild` is the single build engine: the terminal, Zed, VS Code and
Visual Studio integrations all invoke these same commands.

```text
usage: nukebuild [--version] [--config PATH] [--profile NAME] [--toolchain ID]
                 [-D NAME[:TYPE]=VALUE] [--rediscover] [-j N] [--dry-run]
                 [--no-color] [-v] [-q] COMMAND ...
```

Options work **before or after** the command name
(`nukebuild --profile release build` and `nukebuild build --profile release`
are equivalent).

## Global options

| Option | Meaning |
| --- | --- |
| `--config PATH` | explicit configuration file (default: discover `build.py` upwards from the CWD) |
| `--profile NAME` | build profile (default: the project's `default_profile`) |
| `--toolchain ID` | `msvc` · `gcc` · `clang` · `clang-cl` — always wins when given; see [Toolchain resolution](#toolchain-resolution) below for what applies otherwise |
| `-D, --define NAME[:TYPE]=VALUE` | set/override a persistent project cache variable; repeatable |
| `--rediscover` | ignore cached toolchain discovery and probe the environment again |
| `-j, --jobs N` | maximum parallel actions, **N ≥ 1** (default: number of CPUs; smaller values are usage errors) |
| `--dry-run` | print the build plan without executing anything |
| `--no-color` | disable colored output (also honors `NO_COLOR`) |
| `-v, --verbose` | show up-to-date decisions and capability detail |
| `-q, --quiet` | only warnings and errors |
| `--version` | print the version |

## Toolchain resolution

Without an explicit `--toolchain`, the toolchain to build with is resolved
in this order:

1. **`--toolchain ID`** — always wins.
2. **The selection stored by a previous `nukebuild configure`**
   (`Build/nukebuild/configure.json`), *if it is still applicable* — see
   below.
3. **The project's declared requirement** — `Project(toolchain="...")` in
   `build.py`, if set (see [api.md](api.md)).
4. **The platform default** — MSVC on Windows, otherwise the first available
   of GCC/Clang.

### Why a stored selection can stop applying

`configure.json` now records an `"explicit"` boolean alongside the
toolchain, recording how that selection was obtained:

```json
{
  "toolchain": "gcc",
  "explicit": false,
  "description": "gcc 13.3.0 (/usr/bin/g++)",
  "version": "13.3.0",
  "default_profile": "debug",
  "configured_at": "2026-12-04T20:44:54+00:00"
}
```

- `"explicit": true` — the user ran `configure --toolchain X`. This
  selection is a deliberate choice and is always honored again by later
  `build`/`run`/etc., exactly like an explicit `--toolchain` flag would be,
  even if the project's `toolchain=` declaration is later changed to
  something else. Reconfigure explicitly to change it.
- `"explicit": false` — `configure` was run without `--toolchain`, so the
  stored value is whatever the project's declaration or the platform
  default resolved to *at that time*. If the project's `toolchain=`
  declaration is later changed to a different value, this stored selection
  is stale — it no longer reflects what the project currently requires — and
  is **ignored** in favor of re-resolving against the project's current
  declaration. If the project declares nothing, or still declares the same
  value, the stored selection is reused as before.

A `configure.json` written before this field existed has no `"explicit"`
key at all; it is treated as `false` (implicit) — the safer assumption, so
an old stored selection can't silently out-live a newly added or changed
`toolchain=` declaration.

```text
$ nukebuild configure                 # implicit: resolves the project/platform default
$ nukebuild configure --toolchain gcc # explicit: sticks until reconfigured
```

## Commands

### `nukebuild init`

`nukebuild init .` initializes the current directory, and `nukebuild init MyApp`
creates a project directory. If `build.py` already exists, it is validated
and reused without modification. No C++ source file is required for
initialization.

The interactive wizard follows four steps:

1. **Project name and location.** Choose a new directory or an existing one.
2. **Project template.** `empty` creates only `build.py`; the executable,
   static-library and shared-library templates also create starter source
   files. Third-party packages can add templates through the
   `nukebuild.templates` Python entry-point group.
3. **Build environment.** Select automatic detection or an available MSVC,
   GCC, Clang or Clang-CL toolchain. A selected toolchain is stored in the
   generated project configuration.
4. **IDE integration.** NukeBuild inspects the project directory for Visual
   Studio Open Folder settings (`CppProperties.json` and `.vs` task/launch
   files), legacy solution/project files, `.vscode` workspace files and `.zed`
   workspace files. Detected environments are listed first and recommended.
   Existing user-owned IDE tasks and configurations are preserved when
   NukeBuild integration files are generated.

The `empty` template is useful when source files are managed separately or
will be added later. Empty projects are valid configurations, but have no
build target until one is added to `build.py`.

```text
$ nukebuild init .
$ nukebuild init MyApp
$ nukebuild init --no-interactive --name hello --template executable
$ nukebuild init . --no-interactive --ide zed
```

Options: `--name NAME`, `--directory PATH`, `--template ID`, `--toolchain ID`,
`--ide {visualstudio,vscode,zed}`, and `--no-interactive`. In non-interactive
mode, a new directory defaults to the executable template; an existing
project directory defaults to the empty template.


### `nukebuild build [TARGET…]`

Build targets incrementally and in parallel. With no target names, builds
**every** target in dependency order; otherwise builds the named targets
plus their transitive dependencies. Up-to-date actions are skipped (visible
with `-v`), and nothing runs when everything is fresh.

```text
$ nukebuild build
[nukebuild] [1/3] C++ src/main.cpp
[nukebuild] [2/3] C++ src/util.cpp
[nukebuild] [3/3] app
[nukebuild] OK build succeeded: 3 ran, 0 up-to-date (0.2s)

$ nukebuild build
[nukebuild] OK build succeeded: 0 ran, 3 up-to-date (0.0s)
```

`--dry-run` prints the full plan (every compile, archive and link with its
output path) without invoking a compiler.

### `nukebuild rebuild [TARGET…]`

Same as `build`, but ignores up-to-date state — every planned action runs.
Nothing is deleted first (that is what `clean` is for).

### `nukebuild clean`

Removes generated build artifacts under the NukeBuild-managed directory
(`<build_dir>/nukebuild/`, default `Build/nukebuild/`). Persistent project
cache variables (`cache.json`) and the configured toolchain selection
(`configure.json`) are preserved. Cleaning twice is fine.

### `nukebuild run [TARGET] [-- ARGS…]`

Builds (if needed) and runs an executable target. Default target: the one
set by `project.set_default_target(...)`, else the first executable. The
program's exit code is forwarded. An unknown or non-executable target name
is a clean error listing the available executables.

```text
$ nukebuild run app -- --verbose
```

### `nukebuild test [TEST…]`

Runs the tests registered with `project.test(...)`. With no names, all tests
run in declaration order; supplying names selects a subset. If a test command
starts with the name of an executable target, that target and its dependencies
are built first through the normal incremental build pipeline. Test output is
shown on failure, the command returns non-zero if any test fails, and an
optional per-test timeout is supported.

```text
$ nukebuild test --list
$ nukebuild test
$ nukebuild test unit integration --stop-on-failure
$ nukebuild test --no-build   # use already-built executable targets
```

Options: `--list` lists registrations, `--no-build` skips building target
commands (the expected executable must already exist), and
`--stop-on-failure` stops after the first failure. `--dry-run` prints the
selected tests without executing them.

### `nukebuild targets`

Lists the project's profiles and targets (with dependencies) without
invoking a compiler.

### `nukebuild configure [--toolchain ID] [--profile NAME]`

Resolves and validates the toolchain (see
[Toolchain resolution](#toolchain-resolution)), plans the full project to
prove it works end to end, and stores the selection, along with whether it
was explicitly requested, in `Build/nukebuild/configure.json`. Later
`build`/`rebuild` calls without `--toolchain` reuse this selection — unless
it has gone stale (see above), in which case they re-resolve automatically.

### `nukebuild compdb [--output PATH]`

Generates `compile_commands.json` (default: project root) from the
**actual** build commands — the exact argv, directory, file and output for
every translation unit. See the IDE integration docs.

### `nukebuild ide generate {zed|vscode|visualstudio} [--force]`

Generates editor integration files that invoke this CLI (see
[ide-integration.md](ide-integration.md)). The listed names are the
registered development environments (the `DevelopmentEnvironment` contract
and its registry); a newly registered environment appears here without CLI
changes:

- `zed` — `.zed/tasks.json` (build/rebuild/clean/run tasks); needs no
  compiler — tasks only invoke the CLI
- `vscode` — `.vscode/tasks.json` (with toolchain-appropriate problem
  matchers) + `.vscode/c_cpp_properties.json` (IntelliSense with compiler
  path, C++ standard, and for MSVC the Windows SDK version)
- `visualstudio` — `CppProperties.json`, `.vs/tasks.vs.json`, and
  `.vs/launch.vs.json` for Visual Studio Open Folder integration; opens the
  real project directory without generated `.sln` / `.vcxproj` files

Each environment generates every integration operation it supports; which
operations need a toolchain is decided per operation (task-only generation
never does). `--force` replaces generated integration JSON files instead of merging with
existing user entries.

### `nukebuild cache {list|get|set|unset|clear}`

Manages the persistent project cache. `list` shows all entries, `get NAME`
prints one value, `set NAME[:TYPE]=VALUE` changes one value, `unset NAME`
removes one entry, and `clear` removes all entries. The next configuration load
may declare an unset variable again with its configured default.

```text
$ nukebuild cache set SDL_ROOT:PATH=C:/Libraries/SDL
$ nukebuild cache get SDL_ROOT
C:/Libraries/SDL
```

### `nukebuild doctor [--verbose] [--rediscover]`

Environment diagnostics, never builds: NukeBuild/Python versions, the
loaded project, the project's declared toolchain requirement (`"none
(platform default)"` if it declares none), the configured (stored)
toolchain, and every known toolchain with availability and the exact reason
when unavailable. MSVC discovery results are stored per-user and reused for
up to 24 hours while their paths remain valid; `--rediscover` forces a fresh
probe. The default global storage location is `%LOCALAPPDATA%\NukeBuild` on
Windows, `~/Library/Caches/NukeBuild` on macOS, and `$XDG_CACHE_HOME/nukebuild`
(or `~/.cache/nukebuild`) on Linux. Set `NUKEBUILD_HOME` to override it.
With `--verbose`, each available toolchain also reports
its capabilities: the compiler executable path and the system include
directories it searches.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | success |
| 1 | any NukeBuild failure: configuration error, missing toolchain, compilation or link failure |
| 2 | CLI usage error (unknown command, bad `--jobs`, ...) |
| 130 | interrupted (Ctrl-C) |

`nukebuild run` forwards the executed program's own exit code.

## Cancellation

Ctrl-C stops the build safely: no new actions are scheduled, running
compilations are awaited, and because the incremental state is saved
atomically after every completed action, the next build resumes exactly
where it stopped.

## Output contract

- Progress lines: `[nukebuild] [i/n] <action>`.
- Compiler/linker output is preserved **verbatim** on failure — the raw
  diagnostics you would see running the tool by hand (and what IDE problem
  matchers need).
- `--quiet` silences progress; errors always print.


### `nukebuild docs [build|open|status|clean]`

Builds and manages the offline documentation site. `docs build` generates the
NukeBuild reference and the current project's configuration reference under
`<build_dir>/nukebuild/docs/site/` (default: `Build/nukebuild/docs/site/`).
The site is static HTML and works without a network connection.

```text
$ nukebuild docs build
$ nukebuild docs open          # open index.html in the default browser
$ nukebuild docs open --ide    # open documentation sources in an available IDE
$ nukebuild docs status
$ nukebuild docs clean         # remove only generated documentation
```

Use `--scope reference` to build only NukeBuild's reference, or
`--scope project` to build only the current project's reference. The project
page is generated from the validated project model; update `build.py` and
rebuild the docs to refresh it.

See [Documentation System](documentation.md) for generation, opening, status, cleanup, and output details.

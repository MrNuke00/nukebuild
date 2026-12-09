# IDE Integration

One rule governs all of it (specification §8): **the IDEs invoke the same
NukeBuild CLI** — there is exactly one build engine. Generated integration
files are bridges, not second build systems. IDE integration is separate
from compiler execution: generators receive the resolved toolchain's
*capabilities* (compiler path, language standard, system include
directories, SDK version), never the build runner.

```text
nukebuild ide generate zed            # .zed/tasks.json + settings.json + compile_commands.json
nukebuild ide generate vscode      # .vscode/tasks.json + c_cpp_properties.json + compile_commands.json
nukebuild ide generate visualstudio  # CppProperties.json + .vs/tasks.vs.json + .vs/launch.vs.json
nukebuild compdb                     # generic compile_commands.json in the project root
```

## The development environment contract

Every integration implements `DevelopmentEnvironment`
(`nukebuild.ide.base`) — the base class that defines **what NukeBuild needs**
from a development environment, never how a particular IDE fulfils it.
NukeBuild's core (the CLI) talks to environments only through this contract
and the registry (`nukebuild.ide.registry`); it contains no IDE-specific
conditions, and the `ide generate` choices are the registered environments.

The contract is lifecycle-oriented. The CLI creates one `IntegrationRequest`
and calls `environment.configure(request)`. The base class executes the
provider's supported operations in a stable order and returns an
`EnvironmentConfiguration` containing every generated path and follow-up
note. Providers therefore own the full IDE-facing configuration pass, while
the CLI remains IDE-agnostic.

Task semantics are shared through `EnvironmentTask` (stable `nukebuild:`
labels, command, arguments and build grouping). VS Code and Zed translate
these neutral task definitions into their own native schemas; they do not
share or overwrite each other's editor-specific files. Visual Studio uses
its native Open Folder task schema (`tasks.vs.json`) rather than MSBuild/NMake.

The contract's operations are independent capabilities — an environment
implements exactly the ones it supports and needs (the rest default to "not
supported"; nothing is forced):

| Operation | What it configures | Implemented by |
| --- | --- | --- |
| `configure_build_integration` | tasks/commands that let the environment invoke the `nukebuild` CLI (build/rebuild/clean/run) | Zed, VS Code |
| `configure_intellisense` | language intelligence from compiler information — compiler path, include directories, definitions, language standard | Zed, VS Code |
| `configure_project_integration` | environment-specific workspace/project settings and launch configurations | Visual Studio |

Requirements belong to **operations**, not environments: operations that
need compiler information (language intelligence, diagnostics matching,
toolchain-specific output paths) call `request.toolchain()` — the toolchain
is resolved and validated on demand, and reported missing only then.
Operations that only generate CLI-invoking tasks never call it. Language
intelligence operations do resolve a toolchain because they need the exact
compiler arguments and include paths. There is deliberately no environment-
wide "requires toolchain" flag.

An operation does not have to be performed by the IDE itself: external tools
and commands are valid mechanisms (every current integration delegates its
building to the external `nukebuild` CLI), and IDE-specific behavior — file
formats, merge rules, advice — stays inside the implementation.

### Adding a new environment

1. Subclass `DevelopmentEnvironment` in a new module under
   `nukebuild/ide/`, implementing `identifier`, `description`, optional
   `detect()`, shared `task_definitions()`, and the integration operations it
   supports.
2. Return `IntegrationResult` from each implemented operation. The base
   `configure()` method orchestrates them and returns an
   `EnvironmentConfiguration`.
3. Register the instance with `register_environment(...)`
   (built-ins register in `nukebuild/ide/__init__.py`).

The CLI picks it up unchanged — no NukeBuild core component or existing
environment is modified.

## Language intelligence: `compile_commands.json` and LSP

`nukebuild compdb` writes the compilation database from the **actual build
plan** — for every translation unit, the exact `argv` the build runs
(response files expanded), the directory, the file, and the output. Nothing
is reconstructed or approximated.

This file is the standard integration surface for **clangd and every
LSP-compatible C++ tool**. IDE integrations place a copy in the directory
owned by that IDE and configure the language service to read that exact file.
The standalone `nukebuild compdb` command continues to write a generic database
at the project root by default, or to a custom path with `--output`. Profiles
and toolchains are honored (`nukebuild compdb --profile release --toolchain msvc`).

## What each tool receives

| Information | Zed | VS Code (ms-vscode.cpptools) | clangd / LSP |
| --- | --- | --- | --- |
| Compiler path | via compdb argv[0] | `compilerPath` in c_cpp_properties.json | via compdb argv[0] |
| Compiler arguments | compdb (exact argv) | `compileCommands` pointer → compdb | compdb (exact argv) |
| Include directories | compdb | `includePath` + compdb | compdb |
| System include directories | compdb implies them | implied by `compilerPath`; visible in `nukebuild doctor --verbose` | compdb implies them |
| Macro definitions | compdb | `defines` + compdb | compdb |
| Language standard | compdb (`-std:` / `-std=`) | `cppStandard` + compdb | compdb |
| Target architecture | compdb | `intelliSenseMode` (`msvc-x64` / `gcc-x64`) | compdb |
| Compiler-specific settings | — | problem matcher per toolchain | — |
| Windows SDK version | — | `windowsSdkVersion` (MSVC) | — |

## Zed

`.zed/tasks.json` gains four tasks — `nukebuild: build`, `: rebuild`,
`: clean`, `: run` — each invoking the CLI with the worktree root as
working directory. `.zed/compile_commands.json` contains the exact commands
from the active NukeBuild plan. `.zed/settings.json` configures Zed's clangd
adapter with `--compile-commands-dir=.zed`, so the database remains inside
Zed's own directory rather than the project root. Existing settings and
user tasks are merged; generated task entries are replaced on regeneration.
Because IntelliSense requires real compiler arguments, Zed generation now
resolves and validates the selected toolchain.

## Visual Studio Code

Three files are generated; the JSON configuration files are merged safely:

- `.vscode/tasks.json` — build (default build task), rebuild, clean and
  run tasks. The **problem matcher matches the active toolchain**: `$gcc`
  for GCC/Clang, an MSVC `file(line): error Cxxxx:` matcher for
  MSVC/clang-cl — so diagnostics land in the Problems panel.
- `.vscode/compile_commands.json` — the exact compilation database generated
  from the active NukeBuild plan.
- `.vscode/c_cpp_properties.json` — a `NukeBuild` configuration carrying
  the union of your include paths and definitions, the resolved compiler
  path (`compilerPath`), the C++ standard (`cppStandard`), the IntelliSense
  mode, the `compileCommands` pointer to `.vscode/compile_commands.json` and — for MSVC — the Windows SDK
  version (`windowsSdkVersion`). Your own configurations are preserved.

Regeneration replaces only the generated entries; unparseable existing
files are refused (with a clear message) rather than overwritten — use
`--force` if you really want that.

## Visual Studio 2022–2026

Visual Studio uses its native **Open Folder** project model. NukeBuild does
not generate a `.sln` or `.vcxproj`: Visual Studio opens the project directory
itself and displays the actual folders and files on disk, rather than a
manually maintained list of source entries. Microsoft documents this workflow
for third-party build systems and explicitly states that no solution or
project file is loaded. <https://learn.microsoft.com/en-us/cpp/build/open-folder-projects-cpp?view=msvc-170>

NukeBuild generates these settings:

- `CppProperties.json` — separate Debug/Release C++ IntelliSense configurations,
  kept at the workspace root because Visual Studio requires this location;
  project include directories, compiler system include directories,
  preprocessor definitions and language-standard switches, plus the appropriate
  Visual Studio compiler environment (`msvc_x64` for MSVC/clang-cl).
- `.vs/tasks.vs.json` — Build and Rebuild tasks for each configured profile,
  Clean, and Run tasks for executable targets. Every task invokes the same
  `nukebuild` CLI from the workspace root. Visual Studio's Open Folder task
  schema supports custom build tasks for third-party build systems.
- `.vs/launch.vs.json` — launch entries for each executable target and build
  profile, using the output paths calculated by NukeBuild.

Visual Studio fixes the locations of these native Open Folder files. The task
and launch files are grouped together under the hidden `.vs` directory, while
`CppProperties.json` must remain at the workspace root for C++ browsing and
IntelliSense. Moving all three into a custom NukeBuild directory would stop
Visual Studio from loading the browsing configuration. Run tasks are scoped
to their corresponding generated executable path; task and startup labels
share the same target/profile naming scheme.

The files are merged safely: existing user configurations/tasks are retained
and only NukeBuild-owned entries are replaced. `--force` explicitly replaces
the generated JSON files.

To use the integration, open the project directory with **File → Open →
Folder** in Visual Studio 2022. Do not open a generated `.sln`; NukeBuild no
longer creates one for this integration. Visual Studio's Open Folder workflow
uses `CppProperties.json` for C++ browsing configuration and
`tasks.vs.json` / `launch.vs.json` for tasks and launch settings. See the
[Microsoft Open Folder guide](https://learn.microsoft.com/en-us/cpp/build/open-folder-projects-cpp?view=msvc-170)
and [task configuration reference](https://learn.microsoft.com/en-us/visualstudio/ide/customize-build-and-debug-tasks-in-visual-studio?view=vs-2022).

**Support level: implemented, not yet validated inside a real Visual Studio
2022 session.** Unit tests verify generated JSON structure, profile/target
mapping, merging, and preservation of user entries. Actual Solution Explorer,
IntelliSense, task execution, and debugger behavior still require a live
Visual Studio check. The integration requires `nukebuild` to be available in
the environment inherited by Visual Studio.

## What the integrations never do

- Never modify files outside the generated/merged set.
- Never implement their own compilation, dependency tracking or cleaning.
- Never hide what runs: every task's command line is visible and is the
  same CLI you run yourself.

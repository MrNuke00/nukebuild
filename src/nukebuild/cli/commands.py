"""Command implementations.

Thin adapters between the CLI and the build engine. Every function here
receives the parsed arguments and a :class:`Console`, and returns a process
exit code. Argument parsing stays in :mod:`nukebuild.cli.main`; engine
logic stays in the core modules.
"""

from __future__ import annotations

import datetime
import os
import platform as platform_module
import shutil
import subprocess
from argparse import Namespace
from pathlib import Path
from typing import Callable, Dict, List, Optional

import nukebuild
from nukebuild.configuration import load_config
from nukebuild.cache import CacheStore
from nukebuild.diagnostics.errors import ConfigurationError, NukeBuildError
from nukebuild.diagnostics.reporting import Console
from nukebuild.executor.runner import BuildRunner
from nukebuild.ide import IntegrationRequest, find_environment, registered_environments
from nukebuild.incremental.state import BuildState
from nukebuild.model.layout import OutputLayout
from nukebuild.model.project import ProjectModel
from nukebuild.model.target import TargetKind
from nukebuild.planner.plan import BuildPlanner
from nukebuild.toolchains.base import Toolchain
from nukebuild.toolchains.registry import probe_toolchains, resolve_toolchain
from nukebuild.utilities.jsonio import read_json, write_json_atomic

Handler = Callable[[Namespace, Console], int]


def _load_project(args: Namespace) -> ProjectModel:
    """Load the project model and apply any command-line cache definitions."""
    definitions = getattr(args, "define", None) or ()
    if args.config:
        return load_config(Path(args.config), cache_definitions=definitions)
    return load_config(start=Path.cwd(), cache_definitions=definitions)


def _toolchain_for(args: Namespace, model: ProjectModel) -> Toolchain:
    """Explicit --toolchain, else the stored 'configure' selection (if still
    applicable), else the project's declared toolchain, else the platform default.

    A stored selection that was never explicitly chosen by the user (i.e. an
    earlier ``configure`` resolved it implicitly, from the project's own
    declaration or the platform default) is stale, and ignored, once the
    project's current ``toolchain=`` declaration no longer agrees with it —
    otherwise editing the project file would have no effect until the next
    ``configure``. A selection the user *did* explicitly choose (``configure
    --toolchain ...``) is never second-guessed this way: it stays in force,
    exactly as an explicit ``--toolchain`` flag would, until the user
    reconfigures.
    """
    if args.toolchain:
        return resolve_toolchain(
            args.toolchain, force_discovery=getattr(args, "rediscover", False)
        )
    layout = OutputLayout(model.root, model.build_dir)
    if layout.configure_file.is_file():
        try:
            stored = read_json(layout.configure_file)
            stored_toolchain = stored.get("toolchain")
            stored_explicit = bool(stored.get("explicit", False))
            if isinstance(stored_toolchain, str) and stored_toolchain:
                stale = (
                    not stored_explicit
                    and model.toolchain is not None
                    and stored_toolchain != model.toolchain
                )
                if not stale:
                    return resolve_toolchain(
                        stored_toolchain,
                        force_discovery=getattr(args, "rediscover", False),
                    )
        except (ValueError, OSError):
            pass  # unreadable configure state: fall back to the platform default
    return resolve_toolchain(
        None,
        project_default=model.toolchain,
        force_discovery=getattr(args, "rediscover", False),
    )


def _plan_and_state(args: Namespace, model: ProjectModel, targets: List[str]):
    toolchain = _toolchain_for(args, model)
    toolchain.validate()
    plan = BuildPlanner(model, toolchain).plan(
        profile=args.profile, targets=targets or None
    )
    state = BuildState.load(OutputLayout(model.root, model.build_dir).state_file)
    return plan, state


def _refresh_existing_ide_compilation_databases(args: Namespace, model: ProjectModel) -> None:
    """Refresh only IDE databases that have already been generated.

    The full project plan is used even when the current build targets a subset,
    so language servers never lose compile commands for unrelated targets.
    IDE-specific locations are supplied by registered integration providers.
    """
    destinations = [
        path for environment in registered_environments()
        if (path := environment.compilation_database_path(model.root)) is not None
    ]
    if not destinations:
        return
    toolchain = _toolchain_for(args, model)
    toolchain.validate()
    full_plan = BuildPlanner(model, toolchain).plan(profile=args.profile)
    from nukebuild.executor.compile_commands import compile_commands_for_plan, write_compile_commands

    entries = compile_commands_for_plan(full_plan)
    for destination in destinations:
        write_compile_commands(destination, entries)


def _job_count(args: Namespace) -> int:
    """Parallel jobs: -j N, else the machine's CPU count."""
    if args.jobs:
        return args.jobs
    return os.cpu_count() or 1


def init(args: Namespace, console: Console) -> int:
    """Create a new project using the interactive starter wizard."""
    from nukebuild.cli.init import run_init

    return run_init(args, console)


def configure(args: Namespace, console: Console) -> int:
    """Resolve and validate the toolchain, then store the selection."""
    model = _load_project(args)
    toolchain = resolve_toolchain(
        args.toolchain,
        project_default=model.toolchain,
        force_discovery=getattr(args, "rediscover", False),
    )
    toolchain.validate()

    # Planning the whole project proves the toolchain actually produces
    # commands for this configuration before anything is built.
    planner = BuildPlanner(model, toolchain)
    plan = planner.plan(profile=args.profile)

    layout = OutputLayout(model.root, model.build_dir)
    write_json_atomic(
        layout.configure_file,
        {
            "toolchain": toolchain.identifier.value,
            # Recorded so a later build can tell an explicit user choice
            # (sticky — always honored again) apart from a selection that
            # merely followed the project's declaration or the platform
            # default (stale, and ignored, once that declaration changes).
            "explicit": args.toolchain is not None,
            "description": toolchain.description,
            "version": toolchain.version_string,
            "default_profile": model.default_profile,
            "configured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        },
    )
    console.info(f"toolchain: {toolchain.description}")
    console.info(f"profile: {plan.profile.name}")
    console.info(f"targets: {', '.join(model.target_names)}")
    console.info(f"selection stored in {layout.configure_file}")
    console.success(f"configured {model.name}")
    return 0


def build(args: Namespace, console: Console) -> int:
    """Build targets incrementally (default: every target in the project)."""
    model = _load_project(args)
    plan, state = _plan_and_state(args, model, args.targets)
    if not args.dry_run:
        _refresh_existing_ide_compilation_databases(args, model)
    summary = BuildRunner(console).run(
        plan, state, force=False, dry_run=args.dry_run, jobs=_job_count(args)
    )
    if not args.dry_run:
        console.success(f"build succeeded: {summary.describe()}")
    return 0


def rebuild(args: Namespace, console: Console) -> int:
    """Build targets, ignoring up-to-date state (same as build, no delete first)."""
    model = _load_project(args)
    plan, state = _plan_and_state(args, model, args.targets)
    if not args.dry_run:
        _refresh_existing_ide_compilation_databases(args, model)
    summary = BuildRunner(console).run(
        plan, state, force=True, dry_run=args.dry_run, jobs=_job_count(args)
    )
    if not args.dry_run:
        console.success(f"rebuild succeeded: {summary.describe()}")
    return 0


def clean(args: Namespace, console: Console) -> int:
    """Remove managed build artifacts while preserving persistent project settings."""
    model = _load_project(args)
    layout = OutputLayout(model.root, model.build_dir)
    managed = layout.managed_root
    if managed.is_symlink():
        console.error("refusing to clean: the managed build directory is a symbolic link")
        return 1
    try:
        managed.resolve().relative_to(model.root.resolve())
    except ValueError:
        console.error("refusing to clean: the managed build directory escapes the project root")
        return 1
    if managed.resolve() == model.root.resolve():
        console.error("refusing to clean: the managed build directory equals the project root")
        return 1
    if not managed.exists():
        console.info(f"nothing to clean ({managed} does not exist)")
        return 0
    # Cache variables and the configured toolchain are persistent project
    # settings, not build artifacts. Keep them across clean operations.
    for child in managed.iterdir():
        if child.name in {"cache.json", "configure.json"}:
            continue
        if child.is_symlink():
            child.unlink()
        elif child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    if not any(
        (managed / name).exists() or (managed / name).is_symlink()
        for name in ("cache.json", "configure.json")
    ):
        managed.rmdir()
    console.info(f"removed build artifacts from {managed}")
    console.success("clean done (project cache preserved)")
    return 0


def run(args: Namespace, console: Console) -> int:
    """Build (if needed) and run an executable target; forwards the exit code."""
    model = _load_project(args)
    target = args.target if args.target else model.default_run_target()
    if target is None:
        raise ConfigurationError(
            "no executable target to run",
            hint="add one with project.executable(...), or pass a target name",
        )
    if target not in model.targets:
        available = ", ".join(model.executables()) or "none"
        raise ConfigurationError(
            f"unknown target '{target}' (available executables: {available})",
            hint="run 'nukebuild targets' to list every target",
        )
    if model.targets[target].kind is not TargetKind.EXECUTABLE:
        raise ConfigurationError(
            f"target '{target}' is not an executable",
            hint=f"available executables: {', '.join(model.executables()) or 'none'}",
        )
    plan, state = _plan_and_state(args, model, [target])
    if not args.dry_run:
        _refresh_existing_ide_compilation_databases(args, model)
    BuildRunner(console).run(
        plan, state, force=False, dry_run=args.dry_run, jobs=_job_count(args)
    )

    links = [action for action in plan.link_actions if action.target == target]
    executable = links[-1].output
    if not executable.is_file():
        console.error(f"executable was not produced: {executable}")
        return 1

    run_args = list(args.run_args or [])
    if run_args and run_args[0] == "--":
        run_args = run_args[1:]
    console.info(f"running {executable.name} (target '{target}')")
    completed = subprocess.run(
        [str(executable), *run_args], cwd=str(model.root)
    )
    console.info(f"{executable.name} exited with code {completed.returncode}")
    return completed.returncode


def test(args: Namespace, console: Console) -> int:
    """Build and run registered tests with CTest-like selection/reporting."""
    import re
    import time
    import xml.etree.ElementTree as ET
    from concurrent.futures import ThreadPoolExecutor, as_completed

    model = _load_project(args)
    if getattr(args, "list", False):
        if not model.tests:
            console.info("no tests are registered")
            return 0
        console.plain("Registered tests:")
        for item in model.tests.values():
            suffix = f" [labels: {', '.join(item.labels)}]" if item.labels else ""
            console.plain(f"  {item.name}: {' '.join(item.command)}{suffix}")
        return 0

    def compile_pattern(value: Optional[str], option: str):
        if not value:
            return None
        try:
            return re.compile(value)
        except re.error as error:
            raise ConfigurationError(f"invalid {option} regular expression '{value}': {error}") from error

    include_name = compile_pattern(getattr(args, "include_regex", None), "-R")
    exclude_name = compile_pattern(getattr(args, "exclude_regex", None), "-E")
    include_label = compile_pattern(getattr(args, "label_regex", None), "-L")
    exclude_label = compile_pattern(getattr(args, "exclude_label_regex", None), "-LE")

    explicit = list(args.tests or ())
    unknown = [name for name in explicit if name not in model.tests]
    if unknown:
        raise ConfigurationError(
            f"unknown test(s): {', '.join(unknown)}",
            hint=f"available tests: {', '.join(model.tests) or 'none'}; use 'nukebuild test --list'",
        )
    selected = []
    for name, item in model.tests.items():
        if explicit and name not in explicit:
            continue
        if include_name and not include_name.search(name):
            continue
        if exclude_name and exclude_name.search(name):
            continue
        if include_label and not any(include_label.search(label) for label in item.labels):
            continue
        if exclude_label and any(exclude_label.search(label) for label in item.labels):
            continue
        selected.append(name)

    if explicit and not selected:
        console.info("no tests matched the requested filters")
        return 0

    # Resolve CTest-style fixture dependencies. Setup tests run before consumers;
    # cleanup tests run after consumers, including when a consumer fails.
    setup_for: dict[str, list[str]] = {}
    cleanup_for: dict[str, list[str]] = {}
    for name, item in model.tests.items():
        for fixture in item.fixtures_setup:
            setup_for.setdefault(fixture, []).append(name)
        for fixture in item.fixtures_cleanup:
            cleanup_for.setdefault(fixture, []).append(name)
    for name, item in model.tests.items():
        for fixture in (*item.fixtures_setup, *item.fixtures_cleanup, *item.fixtures_required):
            if fixture not in setup_for:
                raise ConfigurationError(f"test '{name}' references fixture '{fixture}' without a setup test")
            if fixture not in cleanup_for:
                # Cleanup is optional, like CTest fixtures.
                continue
    fixture_setup_names = {n for name in selected for f in model.tests[name].fixtures_required for n in setup_for.get(f, [])}
    fixture_cleanup_names = {n for name in selected for f in model.tests[name].fixtures_required for n in cleanup_for.get(f, [])}
    selected = list(dict.fromkeys([*fixture_setup_names, *selected, *fixture_cleanup_names]))
    selected_set = set(selected)

    # Tests may share build targets; plan them once and build once.
    target_names = []
    for name in selected:
        first = model.tests[name].command[0]
        if first in model.targets and first not in target_names:
            target_names.append(first)
    built_outputs = {}
    if target_names:
        plan, state = _plan_and_state(args, model, target_names)
        if not getattr(args, "no_build", False):
            BuildRunner(console).run(plan, state, force=False, dry_run=args.dry_run, jobs=_job_count(args))
        for action in plan.link_actions:
            if action.target in target_names:
                built_outputs[action.target] = action.output
    if args.dry_run:
        for name in selected:
            console.info(f"would run test {name}: {' '.join(model.tests[name].command)}")
        return 0

    def run_one(name: str) -> dict:
        item = model.tests[name]
        command = list(item.command)
        if command[0] in model.targets:
            output = built_outputs.get(command[0])
            if output is None:
                return {"name": name, "status": "failed", "duration": 0.0,
                        "stdout": "", "stderr": f"test target '{command[0]}' was not built"}
            command[0] = str(output)
        elif not Path(command[0]).is_absolute():
            candidate = model.root / command[0]
            if candidate.exists():
                command[0] = str(candidate)
        env = os.environ.copy()
        env.update(item.environment)
        started = time.monotonic()
        try:
            result = subprocess.run(command, cwd=str(item.working_directory), env=env,
                                    capture_output=True, text=True, timeout=item.timeout)
            detail = result.stderr or ("" if result.returncode == 0 else f"exit code {result.returncode}")
            if result.returncode != 0 and not result.stderr:
                detail = f"failed (exit code {result.returncode})"
            return {"name": name, "status": "passed" if result.returncode == 0 else "failed",
                    "duration": time.monotonic() - started, "stdout": result.stdout or "",
                    "stderr": detail, "returncode": result.returncode}
        except subprocess.TimeoutExpired as error:
            out = error.stdout or ""; err = error.stderr or ""
            if isinstance(out, bytes): out = out.decode(errors="replace")
            if isinstance(err, bytes): err = err.decode(errors="replace")
            return {"name": name, "status": "failed", "duration": time.monotonic() - started,
                    "stdout": out, "stderr": err + f"\nTimed out after {item.timeout:g} seconds"}
        except OSError as error:
            return {"name": name, "status": "failed", "duration": time.monotonic() - started,
                    "stdout": "", "stderr": str(error)}

    results: dict[str, dict] = {}
    setup_names = [n for n in selected if model.tests[n].fixtures_setup]
    cleanup_names = [n for n in selected if model.tests[n].fixtures_cleanup]
    normal_names = [n for n in selected if n not in setup_names and n not in cleanup_names]
    failed_fixtures: set[str] = set()
    abort_remaining = False

    def report(result: dict) -> None:
        results[result["name"]] = result
        if result["status"] == "passed":
            console.success(f"{result['name']} passed")
        else:
            console.error(f"test {result['name']} {result['stderr'][:160] or 'failed'}")
        if getattr(args, "verbose", False) or result["status"] == "failed":
            for stream in (result["stdout"], result["stderr"]):
                for line in stream.splitlines():
                    console.plain(line)

    for name in setup_names:
        result = run_one(name); report(result)
        if result["status"] != "passed":
            failed_fixtures.update(model.tests[name].fixtures_setup)
            if getattr(args, "stop_on_failure", False):
                abort_remaining = True
                failed_fixtures.update(
                    fixture for setup_name in setup_names
                    for fixture in model.tests[setup_name].fixtures_setup
                )
                break

    runnable = []
    for name in normal_names:
        required = set(model.tests[name].fixtures_required)
        if abort_remaining or required & failed_fixtures:
            results[name] = {"name": name, "status": "skipped", "duration": 0.0,
                             "stdout": "", "stderr": "required fixture setup failed"}
        else:
            runnable.append(name)

    workers = max(1, int(getattr(args, "jobs", None) or (os.cpu_count() or 1)))
    if runnable:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(run_one, name): name for name in runnable}
            for future in as_completed(futures):
                name = futures[future]
                if future.cancelled():
                    results[name] = {"name": name, "status": "skipped", "duration": 0.0,
                                     "stdout": "", "stderr": "cancelled after an earlier failure"}
                    continue
                report(future.result())
                if getattr(args, "stop_on_failure", False) and any(r["status"] == "failed" for r in results.values()):
                    for pending in futures:
                        if not pending.done():
                            pending.cancel()

    # Always attempt fixture cleanup after the fixture's consumers have run.
    for name in cleanup_names:
        report(run_one(name))

    ordered_results = [results[name] for name in selected if name in results]
    passed = sum(r["status"] == "passed" for r in ordered_results)
    failed = sum(r["status"] == "failed" for r in ordered_results)
    skipped = sum(r["status"] == "skipped" for r in ordered_results)

    report_path = getattr(args, "junit", None)
    if report_path:
        suite = ET.Element("testsuite", name=model.name, tests=str(len(ordered_results)),
                           failures=str(failed), skipped=str(skipped),
                           time=f"{sum(r['duration'] for r in ordered_results):.6f}")
        for result in ordered_results:
            case = ET.SubElement(suite, "testcase", name=result["name"], classname=model.name,
                                 time=f"{result['duration']:.6f}")
            if result["status"] == "failed":
                failure = ET.SubElement(case, "failure", message=result["stderr"][:500])
                failure.text = result["stderr"]
            elif result["status"] == "skipped":
                ET.SubElement(case, "skipped", message=result["stderr"])
            if result["stdout"] or result["stderr"]:
                output = ET.SubElement(case, "system-out"); output.text = result["stdout"]
                error = ET.SubElement(case, "system-err"); error.text = result["stderr"]
        path = Path(report_path)
        if not path.is_absolute(): path = model.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        ET.ElementTree(suite).write(path, encoding="utf-8", xml_declaration=True)
        console.info(f"JUnit report written: {path}")

    console.info(f"test summary: {passed} passed, {failed} failed, {skipped} skipped")
    if failed:
        return 1
    console.success("all tests passed")
    return 0

def targets(args: Namespace, console: Console) -> int:
    """List the project's profiles and targets without invoking a compiler."""
    model = _load_project(args)
    profiles = ", ".join(
        name + (" (default)" if name == model.default_profile else "")
        for name in model.profiles
    )
    console.plain(f"{model.name} {model.version}  [{model.root}]")
    console.plain(f"profiles: {profiles}")
    console.plain("targets:")
    for target in model.targets.values():
        line = f"  {target.name} ({target.kind.value})"
        if target.dependencies:
            line += f"  depends: {', '.join(target.dependencies)}"
        if target.name == model.default_target:
            line += "  [default]"
        console.plain(line)
    return 0


def compdb(args: Namespace, console: Console) -> int:
    """Generate compile_commands.json from the actual build commands."""
    from nukebuild.executor.compile_commands import (
        DATABASE_FILENAME,
        compile_commands_for_plan,
        write_compile_commands,
    )

    model = _load_project(args)
    toolchain = _toolchain_for(args, model)
    toolchain.validate()
    plan = BuildPlanner(model, toolchain).plan(profile=args.profile)
    entries = compile_commands_for_plan(plan)
    output_arg = getattr(args, "output", None)
    output = Path(output_arg) if output_arg else model.root / DATABASE_FILENAME
    write_compile_commands(output, entries)
    console.info(f"wrote {len(entries)} compilation(s) to {output}")
    console.success("compilation database generated")
    return 0


def ide(args: Namespace, console: Console) -> int:
    """Generate editor/IDE integration files that invoke the nukebuild CLI.

    The environment is resolved through the development environment
    registry, and every supported integration operation runs through the
    DevelopmentEnvironment contract — this command contains no IDE-specific
    logic and picks up newly registered environments unchanged.
    """
    if args.ide_command != "generate":
        console.error(f"unknown 'ide' subcommand: {args.ide_command!r} (expected 'generate')")
        return 2
    model = _load_project(args)
    environment = find_environment(args.ide)

    request = IntegrationRequest(
        model,
        force=args.force,
        profile=args.profile,
        # Resolved on demand: only operations that need compiler information
        # impose a toolchain requirement; operations that just generate
        # CLI-invoking tasks never do, so they generate on machines without
        # a compiler installed.
        toolchain_resolver=lambda: _toolchain_for(args, model),
    )
    operations = environment.supported_operations()
    if not operations:
        # supported_operations() may reflect the machine (an external tool an
        # operation delegates to can be missing) — never claim success then.
        console.error(
            f"the {environment.description} integration supports no operations "
            "on this machine; nothing was generated"
        )
        return 1
    configuration = environment.configure(request)
    for operation_label, result in configuration.results:
        for path in result.paths:
            console.info(f"generated {operation_label} in {path}")
        for note in result.notes:
            console.info(note)
    console.success(f"{environment.description} integration generated")
    return 0


def docs(args: Namespace, console: Console) -> int:
    """Build, inspect, open or clean the offline documentation site."""
    from nukebuild.documentation import build_site, clean_docs, docs_status, open_docs

    action = getattr(args, "docs_command", None) or "status"
    model = None
    # Reference documentation is useful even outside a project. Project and
    # combined documentation require a valid build.py and its validated model.
    if action in ("build", "open", "status", "clean"):
        needs_project = action == "build" and getattr(args, "scope", "all") in ("all", "project")
        if needs_project or (action != "build" and (args.config or (Path.cwd() / "build.py").is_file())):
            model = _load_project(args)

    if action == "build":
        try:
            output = build_site(model, scope=getattr(args, "scope", "all"))
        except (OSError, ValueError) as error:
            console.error(f"documentation build failed: {error}")
            return 1
        console.success(f"documentation generated: {output / 'index.html'}")
        return 0
    if action == "open":
        try:
            target = open_docs(model, ide=bool(getattr(args, "ide", False)))
        except (OSError, ValueError) as error:
            console.error(f"cannot open documentation: {error}")
            return 1
        console.info(f"opened documentation location: {target}")
        return 0
    if action == "status":
        output, built, count = docs_status(model)
        console.plain(f"documentation: {'built' if built else 'not built'}")
        console.plain(f"pages: {count}")
        console.plain(f"output: {output}")
        if not built:
            console.info("run 'nukebuild docs build' to generate the site")
        return 0
    if action == "clean":
        try:
            output = clean_docs(model)
        except (OSError, ValueError) as error:
            console.error(f"cannot clean documentation: {error}")
            return 1
        console.success(f"documentation output removed: {output}")
        return 0
    console.error(f"unknown docs subcommand: {action!r}")
    return 2


def cache(args: Namespace, console: Console) -> int:
    """Inspect or edit the project's persistent cache variables."""
    model = _load_project(args)
    store = CacheStore(OutputLayout(model.root, model.build_dir).cache_file)
    action = getattr(args, "cache_command", None)
    if action in (None, "list"):
        entries = store.entries()
        if not entries:
            console.info("project cache is empty")
            return 0
        for entry in entries:
            value = "ON" if entry.value is True else "OFF" if entry.value is False else entry.value
            console.plain(f"{entry.name}:{entry.type}={value}")
            if entry.help:
                console.plain(f"  {entry.help}")
        return 0
    if action == "get":
        entry = store.get(args.name)
        value = "ON" if entry.value is True else "OFF" if entry.value is False else entry.value
        console.plain(str(value))
        return 0
    if action == "set":
        name, value_type, value = store.parse_definition(args.definition)
        store.set(name, value, type=value_type)
        console.success(f"cache variable {name} updated")
        return 0
    if action == "unset":
        if store.unset(args.name):
            console.success(f"cache variable {args.name} removed")
        else:
            console.info(f"cache variable {args.name} was not set")
        return 0
    if action == "clear":
        store.clear()
        console.success("project cache cleared")
        return 0
    console.error(f"unknown cache subcommand: {action!r}")
    return 2


def doctor(args: Namespace, console: Console) -> int:
    """Environment and toolchain diagnostics. Never builds anything."""
    console.plain(
        f"nukebuild {nukebuild.__version__} — python {platform_module.python_version()} "
        f"({platform_module.system()} {platform_module.release()})"
    )

    # Project configuration
    try:
        model = _load_project(args)
        layout = OutputLayout(model.root, model.build_dir)
        profiles = ", ".join(
            name + (" (default)" if name == model.default_profile else "")
            for name in model.profiles
        )
        console.plain(
            f"project: {model.name} {model.version} — {len(model.targets)} target(s) "
            f"({', '.join(model.target_names)})"
        )
        console.plain(f"profiles: {profiles}")
        console.plain(f"toolchain requirement: {model.toolchain or 'none (platform default)'}")
        if layout.configure_file.is_file():
            try:
                stored = read_json(layout.configure_file)
                console.plain(
                    f"configured toolchain: {stored.get('toolchain')} "
                    f"({stored.get('description')})"
                )
            except (ValueError, OSError):
                console.plain(f"configured toolchain: unreadable ({layout.configure_file})")
        else:
            console.plain("configured toolchain: none (run 'nukebuild configure')")
    except NukeBuildError as error:
        console.plain(f"project: not loadable — {error}")

    # Toolchains: discovery, capability detection, validation
    for status in probe_toolchains(force_discovery=getattr(args, "rediscover", False)):
        state = "available" if status.available else "unavailable"
        console.plain(f"toolchain {status.identifier.value}: {state} — {status.detail}")
        if status.available:
            _report_capabilities(status.toolchain, console, args)
            if status.identifier.value == "msvc":
                _report_msvc_details(console, status.toolchain)

    console.plain("done")
    return 0


def _report_capabilities(toolchain: Toolchain, console: Console, args: Namespace) -> None:
    """Capability details of an available toolchain (discovery vs capabilities)."""
    if not getattr(args, "verbose", False):
        return
    compiler = toolchain.compiler_executable
    if compiler is not None:
        console.plain(f"    compiler: {compiler}")
    # GCC exposes useful target metadata through its driver. Keep these
    # details adapter-specific rather than imposing GCC concepts on MSVC.
    target_triple = getattr(toolchain, "target_triple", None)
    if target_triple:
        architecture = getattr(toolchain, "architecture", "unknown")
        console.plain(f"    target: {target_triple} ({architecture})")
    try:
        archiver = getattr(toolchain, "archiver_path", None)
    except NukeBuildError as error:
        console.plain(f"    archiver: unavailable — {error}")
    else:
        if archiver is not None:
            console.plain(f"    archiver: {archiver}")
    system_includes = toolchain.system_include_dirs()
    if system_includes:
        console.plain(f"    system include dirs: {len(system_includes)}")
        for directory in system_includes:
            console.plain(f"      {directory}")


def _report_msvc_details(console: Console, toolchain: Toolchain) -> None:
    """Report the selected MSVC installation without triggering discovery again."""
    installation = getattr(toolchain, "installation", None)
    sdk = getattr(toolchain, "windows_sdk", None)
    if installation is not None:
        console.plain(
            f"  {installation.display_name}: {installation.installation_path} "
            f"(toolset {installation.toolset_version})"
        )
    if sdk is not None:
        console.plain(f"  Windows SDK: {sdk.version} ({sdk.include_root})")


COMMANDS: Dict[str, Handler] = {
    "init": init,
    "configure": configure,
    "build": build,
    "rebuild": rebuild,
    "clean": clean,
    "run": run,
    "targets": targets,
    "compdb": compdb,
    "ide": ide,
    "docs": docs,
    "cache": cache,
    "doctor": doctor,
    "test": test,
}

"""Build execution: run a plan's actions and keep state in sync.

The runner is the only component that turns build actions into processes.
It resolves up-to-date actions against the persistent state, writes response
files, maps failures to typed errors (compile/archive/link) with the tool's
output preserved verbatim, and saves state after every completed action so
interrupted builds resume correctly.

Parallelism is a *scheduling* concern layered on top of the same execution
path: build actions form a small DAG (a target's archive/link waits for its
compiles; a link waits for its dependencies' final actions), and a worker
pool executes ready actions concurrently up to ``jobs``. With ``jobs == 1``
the scheduler runs actions in plan order — the deterministic sequential
behavior the correctness of everything else is built on.

Cancellation is safe: no new actions are scheduled after a failure, running
actions are awaited (the pool shuts down with ``wait=True``), and because
state is saved atomically after every completed action, an interrupted build
simply resumes correctly on the next run.
"""

from __future__ import annotations

import concurrent.futures
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set

from nukebuild.diagnostics.errors import ArchiveError, CompileError, LinkError
from nukebuild.diagnostics.reporting import Console
from nukebuild.executor.process import merged_environment, run_process
from nukebuild.incremental.fingerprints import (
    action_fingerprint,
    dependency_hashes,
    read_dependencies,
)
from nukebuild.incremental.state import BuildState
from nukebuild.planner.plan import ActionKind, BuildAction, BuildPlan
from nukebuild.toolchains.base import Toolchain

_ERROR_TYPES = {
    ActionKind.COMPILE: CompileError,
    ActionKind.ARCHIVE: ArchiveError,
    ActionKind.LINK: LinkError,
}


@dataclass
class RunSummary:
    """What one execution pass did."""

    executed: int = 0
    skipped: int = 0
    duration_seconds: float = 0.0

    def describe(self) -> str:
        return f"{self.executed} ran, {self.skipped} up-to-date ({self.duration_seconds:.1f}s)"


class BuildRunner:
    """Executes build plans: sequential by default, parallel with ``jobs > 1``."""

    def __init__(self, console: Console) -> None:
        self._console = console
        self._state_lock = threading.Lock()

    def run(
        self,
        plan: BuildPlan,
        state: BuildState,
        *,
        force: bool = False,
        dry_run: bool = False,
        jobs: int = 1,
    ) -> RunSummary:
        """Execute ``plan``: skip up-to-date actions, run the rest.

        ``force`` rebuilds everything (rebuild); ``dry_run`` plans and reports
        without executing anything; ``jobs`` is the maximum number of actions
        running concurrently (1 = deterministic sequential plan order).
        """
        if state.corrupted:
            self._console.warn("build state was unreadable; rebuilding everything")

        started = time.monotonic()
        if dry_run:
            summary = self._dry_run(plan, state, force=force)
        elif jobs <= 1:
            summary = self._run_sequential(plan, state, force=force)
        else:
            summary = self._run_parallel(plan, state, force=force, jobs=jobs)
        summary.duration_seconds = time.monotonic() - started
        return summary

    # -- sequential ----------------------------------------------------------

    def _run_sequential(self, plan: BuildPlan, state: BuildState, *, force: bool) -> RunSummary:
        total = len(plan.actions)
        executed = 0
        skipped = 0

        # Actions are checked lazily, in plan order: a link action's
        # up-to-date decision must see the objects its compiles just wrote,
        # so "objects rebuilt but link skipped" can never happen.
        for index, action in enumerate(plan.actions, start=1):
            key = action_fingerprint(action, plan.toolchain)
            if not force and _action_is_up_to_date(state, key, action):
                skipped += 1
                self._console.detail(f"[{index}/{total}] up-to-date {action.description}")
                continue
            self._console.info(f"[{index}/{total}] {action.description}")
            self._execute(plan, action, state)
            executed += 1

        return RunSummary(executed=executed, skipped=skipped)

    # -- parallel --------------------------------------------------------------

    def _run_parallel(
        self, plan: BuildPlan, state: BuildState, *, force: bool, jobs: int
    ) -> RunSummary:
        actions = list(plan.actions)
        total = len(actions)
        executed = 0
        skipped = 0

        dependencies = self._action_dependencies(plan)
        remaining: Dict[int, Set[int]] = {index: set(deps) for index, deps in dependencies.items()}
        dependents: Dict[int, List[int]] = {index: [] for index in range(total)}
        for index, deps in dependencies.items():
            for dependency in deps:
                dependents[dependency].append(index)

        ready = [index for index in range(total) if not remaining[index]]
        failure: Optional[BaseException] = None
        futures: Dict[concurrent.futures.Future, int] = {}
        submitted = 0
        self._pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=jobs, thread_name_prefix="nukebuild"
        )

        def complete(index: int) -> None:
            for dependent in dependents[index]:
                remaining[dependent].discard(index)
                if not remaining[dependent]:
                    ready.append(dependent)

        try:
            while (ready or futures) and failure is None:
                # Schedule every ready action, checking freshness at the
                # moment the action becomes schedulable (its dependencies
                # are finished), so links see freshly written objects.
                while ready and len(futures) < jobs and failure is None:
                    index = ready.pop(0)
                    action = actions[index]
                    key = action_fingerprint(action, plan.toolchain)
                    if not force and _action_is_up_to_date(state, key, action):
                        skipped += 1
                        self._console.detail(f"up-to-date {action.description}")
                        complete(index)
                        continue
                    submitted += 1
                    self._console.info(f"[{submitted}/{total}] {action.description}")
                    future = self._pool.submit(self._execute, plan, action, state)
                    futures[future] = index

                if not futures:
                    continue
                done, _ = concurrent.futures.wait(
                    list(futures), return_when=concurrent.futures.FIRST_COMPLETED
                )
                for future in done:
                    index = futures.pop(future)
                    error = future.exception()
                    if error is not None:
                        if failure is None:
                            failure = error
                        continue
                    executed += 1
                    complete(index)
        finally:
            self._pool.shutdown(wait=True)

        if failure is not None:
            # No new tasks were started after the failure; running tasks
            # finished in the finally block above.
            raise failure

        return RunSummary(executed=executed, skipped=skipped)

    def _action_dependencies(self, plan: BuildPlan) -> Dict[int, Set[int]]:
        """Action-level dependency edges for parallel scheduling."""
        actions = list(plan.actions)
        compiles: Dict[str, List[int]] = {}
        finals: Dict[str, int] = {}
        for index, action in enumerate(actions):
            if action.kind is ActionKind.COMPILE:
                compiles.setdefault(action.target, []).append(index)
            else:
                finals[action.target] = index

        dependencies: Dict[int, Set[int]] = {index: set() for index in range(len(actions))}
        for index, action in enumerate(actions):
            if action.kind is ActionKind.COMPILE:
                continue
            # A target's archive/link waits for all of its compiles...
            dependencies[index].update(compiles.get(action.target, ()))
            # ...and for the final actions of its target dependencies.
            target = plan.model.targets[action.target]
            for dependency in target.dependencies:
                if dependency in finals:
                    dependencies[index].add(finals[dependency])
        return dependencies

    # -- dry run ---------------------------------------------------------------

    def _dry_run(self, plan: BuildPlan, state: BuildState, *, force: bool) -> RunSummary:
        executed = 0
        skipped = 0
        for action in plan.actions:
            key = action_fingerprint(action, plan.toolchain)
            if not force and _action_is_up_to_date(state, key, action):
                skipped += 1
            else:
                executed += 1
        self._console.info(
            f"dry run: {executed} action(s) would run, {skipped} up-to-date"
        )
        self._console.plain(plan.describe())
        return RunSummary(executed=executed, skipped=skipped)

    # -- execution -------------------------------------------------------------

    def _execute(self, plan: BuildPlan, action: BuildAction, state: BuildState) -> None:
        # The compiler must find its output directory (and dependency-file
        # directory) in place: create everything before spawning.
        action.output.parent.mkdir(parents=True, exist_ok=True)
        for output in _additional_outputs(action):
            output.parent.mkdir(parents=True, exist_ok=True)
        if action.dependency_capture is not None and action.dependency_capture.path is not None:
            action.dependency_capture.path.parent.mkdir(parents=True, exist_ok=True)
        self._write_response_files(action)
        environment = merged_environment(plan.toolchain.environment())
        result = run_process(
            action.command,
            env=environment,
            cwd=plan.layout.project_root,
        )
        if result.exit_code != 0:
            # The original tool output is preserved verbatim so the user
            # (and IDE problem matchers) see exactly what the compiler said.
            with self._state_lock:
                self._console.plain(result.output.rstrip("\n"))
            error_type = _ERROR_TYPES[action.kind]
            raise error_type(
                step=action.kind.value,
                argv=result.argv,
                exit_code=result.exit_code,
                output=result.output,
            )

        missing_outputs = [path for path in _additional_outputs(action) if not path.is_file()]
        if missing_outputs:
            raise LinkError(
                step="link",
                argv=result.argv,
                exit_code=1,
                output="linker succeeded but did not produce expected output(s): "
                + ", ".join(str(path) for path in missing_outputs),
            )

        dependencies: List[Path] = []
        if action.kind is ActionKind.COMPILE:
            dependencies = read_dependencies(action, result, cwd=plan.layout.project_root)
        deps = dependency_hashes(dependencies)
        with self._state_lock:
            state.record(action_fingerprint(action, plan.toolchain), action.output, deps)
            state.save()

    def _write_response_files(self, action: BuildAction) -> None:
        for response_file in action.response_files:
            response_file.path.parent.mkdir(parents=True, exist_ok=True)
            content = "\n".join(_quote_response_argument(arg) for arg in response_file.arguments)
            response_file.path.write_text(content + "\n", encoding="utf-8")


def _additional_outputs(action: BuildAction) -> tuple[Path, ...]:
    """Return side outputs produced by a link action (for example import libs)."""
    import_library = getattr(action.settings, "import_library", None)
    return (import_library,) if isinstance(import_library, Path) else ()


def _action_is_up_to_date(state: BuildState, key: str, action: BuildAction) -> bool:
    """An action is fresh only when its primary and every side output exist."""
    return state.is_up_to_date(key, action.output) and all(
        path.is_file() for path in _additional_outputs(action)
    )


def _quote_response_argument(argument: str) -> str:
    """Quote a single response-file argument (MSVC rules: double quotes)."""
    if argument and not any(character in argument for character in ' \t\n"'):
        return argument
    escaped = argument.replace('"', '\\"')
    return f'"{escaped}"'


__all__ = ["BuildRunner", "RunSummary"]

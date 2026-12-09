"""Directed build graph over targets.

Responsibilities (specification §4.4): identify target dependencies, detect
missing dependencies, detect circular dependencies with an exact cycle
path, determine the correct build order, support multiple targets, and
expose parallel execution stages. Ordering is deterministic: dependencies
always precede dependents, and independent targets follow project
registration order.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence, Set

from nukebuild.diagnostics.errors import GraphError
from nukebuild.model.project import ProjectModel

_WHITE, _GRAY, _BLACK = 0, 1, 2


class BuildGraph:
    """Validated dependency graph of a project's targets."""

    def __init__(self, model: ProjectModel) -> None:
        self._targets = dict(model.targets)
        self._registration_order = list(model.targets)
        for target in self._targets.values():
            for dependency in target.dependencies:
                if dependency not in self._targets:
                    raise GraphError(
                        f"target '{target.name}' depends on unknown target '{dependency}'"
                    )

    # -- queries -------------------------------------------------------------

    def dependencies(self, name: str) -> tuple:
        """Direct dependencies of ``name``."""
        self._require(name)
        return tuple(self._targets[name].dependencies)

    def closure(self, names: Iterable[str]) -> Set[str]:
        """``names`` plus all transitive dependencies."""
        for name in names:
            self._require(name)
        seen: Set[str] = set()
        stack = list(names)
        while stack:
            name = stack.pop()
            if name in seen:
                continue
            seen.add(name)
            stack.extend(self._targets[name].dependencies)
        return seen

    def topological_order(self, names: Optional[Sequence[str]] = None) -> List[str]:
        """Dependency-first order; independent targets keep registration order."""
        stages = self.stages(names)
        return [name for stage in stages for name in stage]

    def stages(self, names: Optional[Sequence[str]] = None) -> List[List[str]]:
        """Groups of targets that may build concurrently.

        Stage *k* contains every target whose dependencies all live in
        stages ``< k``; the concatenation of stages is a valid topological
        order. Raises :class:`GraphError` with the exact cycle if one exists.
        """
        subset = self.closure(names) if names else set(self._targets)
        cycle = self._find_cycle(subset)
        if cycle:
            raise GraphError("circular dependency detected: " + " -> ".join(cycle))

        order = [name for name in self._registration_order if name in subset]
        dependents: Dict[str, List[str]] = {name: [] for name in order}
        in_degree = {name: 0 for name in order}
        for name in order:
            for dependency in self._targets[name].dependencies:
                if dependency in subset:
                    dependents[dependency].append(name)
                    in_degree[name] += 1

        current = [name for name in order if in_degree[name] == 0]
        stages: List[List[str]] = []
        while current:
            stages.append(list(current))
            following: List[str] = []
            for name in current:
                for dependent in dependents[name]:
                    in_degree[dependent] -= 1
                    if in_degree[dependent] == 0:
                        following.append(dependent)
            current = following
        return stages

    def order_for(self, requested: Optional[Sequence[str]] = None) -> List[str]:
        """Topological order for a build request.

        ``None`` or empty means every target; otherwise the requested
        targets plus their transitive dependencies. Unknown names raise a
        :class:`GraphError` listing what is available.
        """
        if not requested:
            return self.topological_order()
        unknown = [name for name in requested if name not in self._targets]
        if unknown:
            available = ", ".join(self._registration_order) or "none"
            raise GraphError(
                f"unknown target(s): {', '.join(unknown)} (available: {available})"
            )
        return self.topological_order(list(requested))

    # -- internals -----------------------------------------------------------

    def _require(self, name: str) -> str:
        if name not in self._targets:
            available = ", ".join(self._registration_order) or "none"
            raise GraphError(f"unknown target '{name}' (available: {available})")
        return name

    def _find_cycle(self, subset: Set[str]) -> Optional[List[str]]:
        """Return one dependency cycle as ``a -> b -> ... -> a``, else None."""
        color = {name: _WHITE for name in subset}
        parent: Dict[str, Optional[str]] = {}

        for start in self._registration_order:
            if start not in subset or color[start] != _WHITE:
                continue
            color[start] = _GRAY
            parent[start] = None
            stack = [(start, iter(self._targets[start].dependencies))]
            while stack:
                node, iterator = stack[-1]
                pushed = False
                for dependency in iterator:
                    if dependency not in subset:
                        continue
                    if color[dependency] == _GRAY:
                        path = [node]
                        while path[-1] != dependency:
                            path.append(parent[path[-1]])  # type: ignore[arg-type]
                        path.reverse()
                        return path + [dependency]
                    if color[dependency] == _WHITE:
                        color[dependency] = _GRAY
                        parent[dependency] = node
                        stack.append((dependency, iter(self._targets[dependency].dependencies)))
                        pushed = True
                        break
                if not pushed:
                    color[node] = _BLACK
                    stack.pop()
        return None


__all__ = ["BuildGraph"]

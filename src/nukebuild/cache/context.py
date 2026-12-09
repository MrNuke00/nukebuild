"""Execution context connecting the configuration API to project cache storage."""

from __future__ import annotations

from contextvars import ContextVar, Token
from pathlib import Path
from typing import Iterable, Optional

from nukebuild.cache.store import CacheStore


class CacheSession:
    def __init__(self, project_root: Path, definitions: Iterable[str] = ()) -> None:
        self.project_root = Path(project_root).resolve()
        self.definitions = tuple(definitions)
        self._stores = {}

    def store(self, build_dir: Path) -> CacheStore:
        key = str(Path(build_dir))
        if key not in self._stores:
            path = self.project_root / Path(build_dir) / "nukebuild" / "cache.json"
            self._stores[key] = CacheStore(path)
            if self.definitions:
                self._stores[key].apply_definitions(self.definitions)
                self.definitions = ()
        return self._stores[key]


_ACTIVE_SESSION: ContextVar[Optional[CacheSession]] = ContextVar(
    "nukebuild_cache_session", default=None
)


def activate_cache_session(session: CacheSession) -> Token:
    return _ACTIVE_SESSION.set(session)


def reset_cache_session(token: Token) -> None:
    _ACTIVE_SESSION.reset(token)


def current_cache_store(build_dir: Path) -> CacheStore:
    session = _ACTIVE_SESSION.get()
    if session is None:
        raise RuntimeError("Project.cache_variable() must be called while loading build.py")
    return session.store(build_dir)


__all__ = ["CacheSession", "activate_cache_session", "current_cache_store", "reset_cache_session"]

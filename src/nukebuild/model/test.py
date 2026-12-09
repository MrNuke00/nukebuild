"""Test registration model."""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional, Tuple

@dataclass(frozen=True)
class TestModel:
    name: str
    command: Tuple[str, ...]
    working_directory: Path
    environment: Mapping[str, str] = field(default_factory=dict)
    timeout: Optional[float] = None
    labels: Tuple[str, ...] = ()
    fixtures_setup: Tuple[str, ...] = ()
    fixtures_required: Tuple[str, ...] = ()
    fixtures_cleanup: Tuple[str, ...] = ()

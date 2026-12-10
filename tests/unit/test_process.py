"""Process execution portability tests."""

from __future__ import annotations

from pathlib import Path

from nukebuild.executor.process import subprocess_run
from tests.conftest import write_stub


def test_subprocess_adapter_runs_portable_stub(tmp_path: Path):
    stub = write_stub(tmp_path, "portable-tool", "import sys\nprint('stub:', sys.argv[1])\n")
    result = subprocess_run(
        [str(stub), "argument with spaces"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "stub: argument with spaces"

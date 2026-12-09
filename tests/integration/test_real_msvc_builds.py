"""Integration tests using a real Visual Studio MSVC installation."""

import os
import subprocess
from pathlib import Path

import pytest

from nukebuild.cli.main import main
from nukebuild.diagnostics.errors import ToolchainError
from nukebuild.toolchains.registry import resolve_toolchain
from tests.conftest import write_project


@pytest.fixture
def real_msvc(no_developer_environment):
    """Require a discoverable real MSVC installation and Windows SDK."""
    if os.name != "nt":
        pytest.skip("real MSVC integration tests require Windows")

    try:
        toolchain = resolve_toolchain("msvc")
        toolchain.validate()
    except ToolchainError as error:
        pytest.skip(f"real MSVC toolchain is unavailable: {error}")

    return toolchain


def test_real_msvc_build_run_and_incremental(
    tmp_path, monkeypatch, capsys, real_msvc
):
    """Build and run a real executable, then verify the second build is a no-op."""
    config = """
        from nukebuild import Project

        project = Project("real_msvc", toolchain="msvc")
        project.executable("hello", sources=["src/main.cpp"])
    """

    write_project(
        tmp_path,
        config,
        {
            "src/main.cpp": """
                #include <iostream>

                int main()
                {
                    std::cout << "Hello from real MSVC!" << std::endl;
                    return 0;
                }
            """
        },
    )

    monkeypatch.chdir(tmp_path)

    # First build: compile and link using the discovered MSVC installation.
    result = main(["build", "--toolchain", "msvc"])
    assert result == 0

    executable = (
        tmp_path
        / "Build"
        / "nukebuild"
        / "msvc"
        / "debug"
        / "bin"
        / "hello.exe"
    )
    assert executable.is_file(), f"Expected executable was not created: {executable}"

    # Run the actual Windows executable.
    completed = subprocess.run(
        [str(executable)],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "Hello from real MSVC!" in completed.stdout

    # Second build: no source or configuration changes should be necessary.
    capsys.readouterr()
    result = main(["build", "--toolchain", "msvc"])
    assert result == 0

    output = capsys.readouterr().out
    assert "0 ran" in output, output
    assert "2 up-to-date" in output, output

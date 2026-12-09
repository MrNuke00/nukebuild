"""Unit tests for toolchain probing and resolution."""

from __future__ import annotations

import os

import pytest

from nukebuild.diagnostics.errors import ToolchainError
from nukebuild.model.toolchain import ToolchainId
from nukebuild.toolchains.registry import probe_toolchains, resolve_toolchain
from tests.conftest import requires_gcc


class TestProbe:
    def test_probes_every_toolchain_without_raising(self):
        statuses = probe_toolchains()
        assert {status.identifier for status in statuses} == set(ToolchainId)
        for status in statuses:
            assert isinstance(status.available, bool)
            assert status.detail  # every status explains itself

    @requires_gcc
    def test_gcc_is_available_on_this_platform(self):
        statuses = {status.identifier: status for status in probe_toolchains()}
        # This environment provides a real g++; used by the integration suite.
        assert statuses[ToolchainId.GCC].available


class TestResolve:
    @requires_gcc
    def test_explicit_gcc_resolves(self):
        toolchain = resolve_toolchain("gcc")
        assert toolchain.identifier is ToolchainId.GCC
        assert toolchain.version_string

    def test_unavailable_toolchain_explains_itself(self):
        if os.name == "nt":
            pytest.skip("msvc may be available on Windows")
        with pytest.raises(ToolchainError) as excinfo:
            resolve_toolchain("msvc")
        message = str(excinfo.value)
        assert "toolchain 'msvc' is not available" in message

    def test_unknown_toolchain_lists_available(self):
        with pytest.raises(ToolchainError) as excinfo:
            resolve_toolchain("intel")
        message = str(excinfo.value)
        assert "unknown toolchain 'intel'" in message
        for name in ("msvc", "gcc", "clang", "clang-cl"):
            assert name in message

    @requires_gcc
    def test_default_resolution_prefers_gcc_on_posix(self):
        if os.name == "nt":
            pytest.skip("platform default differs on Windows")
        toolchain = resolve_toolchain()
        assert toolchain.identifier is ToolchainId.GCC


class TestProjectDefault:
    """project_default — the project's own Project(toolchain=...) requirement."""

    @requires_gcc
    def test_project_default_is_used_when_nothing_else_is_requested(self):
        toolchain = resolve_toolchain(None, project_default="gcc")
        assert toolchain.identifier is ToolchainId.GCC

    def test_explicit_request_still_wins_over_project_default(self):
        if os.name == "nt":
            pytest.skip("msvc may be available on Windows")
        with pytest.raises(ToolchainError) as excinfo:
            resolve_toolchain("msvc", project_default="gcc")
        # the explicit request is what gets reported as unavailable/unknown,
        # never silently swapped for the project default
        assert "msvc" in str(excinfo.value)

    def test_unavailable_project_default_names_the_project_as_the_source(self):
        if os.name == "nt":
            pytest.skip("msvc may be available on Windows")
        with pytest.raises(ToolchainError) as excinfo:
            resolve_toolchain(None, project_default="msvc")
        message = str(excinfo.value)
        assert "project declares" in message
        assert "toolchain 'msvc' is not available" in message

    def test_unknown_project_default_is_a_clear_error(self):
        with pytest.raises(ToolchainError) as excinfo:
            resolve_toolchain(None, project_default="intel")
        assert "unknown toolchain 'intel'" in str(excinfo.value)

    @requires_gcc
    def test_project_default_is_ignored_when_nothing_requested_and_absent(self):
        # no project_default at all still falls through to the platform default
        if os.name == "nt":
            pytest.skip("platform default differs on Windows")
        toolchain = resolve_toolchain()
        assert toolchain.identifier is ToolchainId.GCC

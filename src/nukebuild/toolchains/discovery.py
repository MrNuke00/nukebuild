"""Persistent discovery for machine-local compiler installations.

MSVC discovery is installation-aware because Visual Studio is not normally
on PATH. LLVM drivers are conventionally exposed through PATH, but their
resolved executable paths are cached per user so repeated invocations use a
stable local installation until the search environment changes or the cache
is explicitly refreshed.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import time
from pathlib import Path
from typing import Optional

from nukebuild.cache.global_store import GlobalStorage
from nukebuild.diagnostics.errors import ToolchainError
from nukebuild.toolchains.msvc import MsvcInstallation, MsvcLocator, MsvcToolchain, WindowsSdk

_MSVC_CACHE_SCHEMA = 1
_MSVC_CACHE_TTL_SECONDS = 24 * 60 * 60
_LLVM_CACHE_SCHEMA = 3
_LLVM_CACHE_TTL_SECONDS = 24 * 60 * 60
_GCC_CACHE_SCHEMA = 1
_GCC_CACHE_TTL_SECONDS = 24 * 60 * 60


def _cached_msvc(locator: MsvcLocator) -> Optional[tuple]:
    """Return a still-valid cached MSVC installation and SDK, if available."""
    data = GlobalStorage().read_toolchains().get("msvc")
    if not isinstance(data, dict) or data.get("schema") != _MSVC_CACHE_SCHEMA:
        return None
    try:
        discovered_at = float(data.get("discovered_at", 0))
    except (TypeError, ValueError):
        return None
    now = time.time()
    if discovered_at <= 0 or discovered_at > now + 300 or now - discovered_at > _MSVC_CACHE_TTL_SECONDS:
        return None
    if data.get("windows_kits_root") != str(locator._windows_kits_root):
        return None
    if data.get("program_files") != str(locator._program_files):
        return None
    if data.get("vswhere_path") != str(locator._vswhere_path):
        return None
    raw_installation = data.get("installation")
    raw_sdk = data.get("sdk")
    if not isinstance(raw_installation, dict) or not isinstance(raw_sdk, dict):
        return None
    try:
        installation = MsvcInstallation(
            installation_path=Path(raw_installation["installation_path"]),
            display_name=str(raw_installation["display_name"]),
            vc_tools_dir=Path(raw_installation["vc_tools_dir"]),
            toolset_version=str(raw_installation["toolset_version"]),
            cl_path=Path(raw_installation["cl_path"]),
            linker_path=Path(raw_installation["linker_path"]),
            librarian_path=Path(raw_installation["librarian_path"]),
            arch=str(raw_installation.get("arch", "x64")),
        )
        sdk = WindowsSdk(
            version=str(raw_sdk["version"]),
            include_root=Path(raw_sdk["include_root"]),
            lib_root=Path(raw_sdk["lib_root"]),
        )
    except (KeyError, TypeError, ValueError):
        return None
    if not installation.installation_path.is_dir() or not installation.vc_tools_dir.is_dir():
        return None
    if not all(path.is_file() for path in (
        installation.cl_path, installation.linker_path, installation.librarian_path
    )):
        return None
    if not all((sdk.include_root / name).is_dir() for name in ("ucrt", "shared", "um")):
        return None
    if not all((sdk.lib_root / name / "x64").is_dir() for name in ("ucrt", "um")):
        return None
    return installation, sdk


def _store_msvc(locator: MsvcLocator, installation: MsvcInstallation, sdk: WindowsSdk) -> None:
    storage = GlobalStorage()
    data = storage.read_toolchains()
    data["msvc"] = {
        "schema": _MSVC_CACHE_SCHEMA,
        "discovered_at": time.time(),
        "windows_kits_root": str(locator._windows_kits_root),
        "program_files": str(locator._program_files),
        "vswhere_path": str(locator._vswhere_path),
        "installation": {
            "installation_path": str(installation.installation_path),
            "display_name": installation.display_name,
            "vc_tools_dir": str(installation.vc_tools_dir),
            "toolset_version": installation.toolset_version,
            "cl_path": str(installation.cl_path),
            "linker_path": str(installation.linker_path),
            "librarian_path": str(installation.librarian_path),
            "arch": installation.arch,
        },
        "sdk": {
            "version": sdk.version,
            "include_root": str(sdk.include_root),
            "lib_root": str(sdk.lib_root),
        },
    }
    storage.write_toolchains(data)


def discover_msvc(*, force_discovery: bool = False) -> MsvcToolchain:
    locator = MsvcLocator()
    # A Developer Prompt is a live, user-selected environment. Never replace
    # it with a machine-wide cached installation.
    in_developer_environment = bool(os.environ.get("VCToolsInstallDir"))
    if not force_discovery and not in_developer_environment:
        cached = _cached_msvc(locator)
        if cached is not None:
            return MsvcToolchain(*cached)
    installation = locator.locate()
    sdk = locator.find_windows_sdk()
    if not in_developer_environment:
        _store_msvc(locator, installation, sdk)
    return MsvcToolchain(installation, sdk)


def _llvm_candidates(name: str) -> tuple[Path, ...]:
    """Return conventional LLVM locations in addition to PATH lookup."""
    candidates = []
    install_dir = os.environ.get("LLVMInstallDir")
    if install_dir:
        root = Path(install_dir).expanduser()
        candidates.extend((root / "bin" / name, root / "bin" / f"{name}.exe"))
    if os.name == "nt":
        for variable in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
            root = os.environ.get(variable)
            if root:
                candidates.append(Path(root) / "LLVM" / "bin" / f"{name}.exe")
    return tuple(candidates)


def _llvm_search_environment_fingerprint() -> str:
    """Hash search inputs instead of persisting a potentially sensitive PATH."""
    search_inputs = os.environ.get("PATH", "") + "\0" + os.environ.get("LLVMInstallDir", "")
    return hashlib.sha256(search_inputs.encode("utf-8", errors="surrogatepass")).hexdigest()


def _valid_cached_llvm(path_value: object, data: dict, now: float) -> Optional[Path]:
    if not isinstance(path_value, str) or not path_value:
        return None
    try:
        discovered_at = float(data.get("discovered_at", 0))
        path = Path(path_value)
    except (TypeError, ValueError):
        return None
    if discovered_at <= 0 or discovered_at > now + 300 or now - discovered_at > _LLVM_CACHE_TTL_SECONDS:
        return None
    if data.get("search_environment") != _llvm_search_environment_fingerprint():
        return None
    if not path.is_file():
        return None
    return path



def _gcc_candidates(name: str) -> tuple[Path, ...]:
    """Return conventional MinGW/MSYS2 locations in addition to PATH."""
    candidates = []
    for variable in ("MINGW_HOME", "MINGW_ROOT", "MINGW_PREFIX", "MSYS2_ROOT", "MSYS2_HOME"):
        value = os.environ.get(variable)
        if not value:
            continue
        root = Path(value).expanduser()
        candidates.extend((
            root / "bin" / name,
            root / "mingw64" / "bin" / name,
            root / "ucrt64" / "bin" / name,
        ))
    return tuple(candidates)


def _gcc_search_environment_fingerprint() -> str:
    """Hash compiler search inputs without persisting PATH contents."""
    names = ("PATH", "PATHEXT", "MINGW_HOME", "MINGW_ROOT", "MINGW_PREFIX", "MSYS2_ROOT", "MSYS2_HOME")
    search_inputs = "\0".join(os.environ.get(name, "") for name in names)
    return hashlib.sha256(search_inputs.encode("utf-8", errors="surrogatepass")).hexdigest()


def discover_gcc_driver(name: str = "g++", *, force_discovery: bool = False) -> Path:
    """Discover and persist the GCC C++ driver path for the current user."""
    storage = GlobalStorage()
    all_data = storage.read_toolchains()
    cached_data = all_data.get("gcc")
    now = time.time()
    if not force_discovery and isinstance(cached_data, dict) and cached_data.get("schema") == _GCC_CACHE_SCHEMA:
        path_value = cached_data.get("path")
        try:
            discovered_at = float(cached_data.get("discovered_at", 0))
            cached_path = Path(path_value) if isinstance(path_value, str) and path_value else None
        except (TypeError, ValueError):
            cached_path = None
            discovered_at = 0
        if (
            cached_path is not None
            and discovered_at > 0
            and discovered_at <= now + 300
            and now - discovered_at <= _GCC_CACHE_TTL_SECONDS
            and cached_data.get("search_environment") == _gcc_search_environment_fingerprint()
            and cached_path.is_file()
        ):
            return cached_path

    found = shutil.which(name)
    compiler = Path(found) if found else next(
        (candidate for candidate in _gcc_candidates(name) if candidate.is_file()), None
    )
    if compiler is None:
        raise ToolchainError(
            f"compiler '{name}' not found on PATH or in known MinGW locations",
            tool=name,
            hint="install GCC/MinGW-w64, add its bin directory to PATH, or set MINGW_HOME/MSYS2_ROOT",
        )

    # Keep the discovered spelling and do not resolve symlinks: compiler
    # driver names can select different GCC target variants.
    compiler = compiler.absolute()
    all_data["gcc"] = {
        "schema": _GCC_CACHE_SCHEMA,
        "discovered_at": now,
        "path": str(compiler),
        "search_environment": _gcc_search_environment_fingerprint(),
    }
    storage.write_toolchains(all_data)
    return compiler


def discover_llvm_driver(name: str, *, cache_key: str, force_discovery: bool = False) -> Path:
    """Locate a Clang-family driver and cache its resolved path per user.

    The cache is invalidated when PATH/LLVMInstallDir changes, when the file
    disappears, when it expires, or when ``--rediscover`` is requested.
    Explicit compiler paths bypass this function entirely.
    """
    storage = GlobalStorage()
    all_data = storage.read_toolchains()
    cached_data = all_data.get(cache_key)
    if not force_discovery and isinstance(cached_data, dict) and cached_data.get("schema") == _LLVM_CACHE_SCHEMA:
        cached = _valid_cached_llvm(cached_data.get("path"), cached_data, time.time())
        if cached is not None:
            return cached

    found = shutil.which(name)
    if found:
        compiler = Path(found)
    else:
        compiler = next((candidate for candidate in _llvm_candidates(name) if candidate.is_file()), None)
    if compiler is None:
        raise ToolchainError(
            f"compiler '{name}' not found",
            tool=name,
            hint="install LLVM, add its bin directory to PATH, or set LLVMInstallDir",
        )

    # Preserve the driver name: clang++/clang-cl may be symlinks to a
    # versioned clang binary, and Clang uses argv[0] to select driver mode.
    # Path.resolve() would turn clang++ into clang-17 and break C++ linking.
    compiler = compiler.absolute()
    all_data[cache_key] = {
        "schema": _LLVM_CACHE_SCHEMA,
        "discovered_at": time.time(),
        "path": str(compiler),
        "search_environment": _llvm_search_environment_fingerprint(),
    }
    storage.write_toolchains(all_data)
    return compiler


__all__ = ["discover_gcc_driver", "discover_llvm_driver", "discover_msvc"]

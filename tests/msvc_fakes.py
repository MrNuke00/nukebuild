"""Shared MSVC test doubles: a synthetic VS layout and working stub tools.

The stub ``cl``/``lib``/``link`` programs mimic the real tools' behavior
closely enough to run *complete simulated MSVC builds* on any OS:

- ``cl``: reads ``/Fo``, ``/sourceDependencies`` and ``@response`` arguments,
  writes an object file and a source-dependencies JSON, fails with ``C1189``
  on ``#error`` sources, and prints the standard MSVC banner. Object content
  is derived from the source content, so simulated incremental builds
  behave like real ones.
- ``lib``: writes the ``/OUT:`` file.
- ``link``: writes the ``/OUT:`` (and ``/IMPLIB:``) files.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

from tests.conftest import write_stub

CL_STUB = r"""#!/usr/bin/env python3
import hashlib
import json
import os
import sys

argv = []
for argument in sys.argv[1:]:
    if argument.startswith("@"):
        with open(argument[1:], "r", encoding="utf-8") as stream:
            argv.extend(line.strip().strip('"') for line in stream if line.strip())
    else:
        argv.append(argument)

output = None
dependencies = None
for index, argument in enumerate(argv):
    if argument.startswith("/Fo"):
        output = argument[len("/Fo"):]
    if argument == "/sourceDependencies" and index + 1 < len(argv):
        dependencies = argv[index + 1]

source = argv[-1]
try:
    content = open(source, "r", encoding="utf-8").read()
except OSError as error:
    print(f"cl : fatal error C1083: cannot open source: {error}")
    sys.exit(2)

if "#error" in content:
    print(f"{source}(1): fatal error C1189: #error: simulated compile failure")
    sys.exit(2)

# Faithful detail: object content depends on source content, so simulated
# incremental builds behave like real ones (a recompiled TU yields new bytes).
digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
if output:
    os.makedirs(os.path.dirname(output), exist_ok=True)
    with open(output, "w", encoding="utf-8") as stream:
        stream.write(f"fake-object:{digest}")
if dependencies:
    os.makedirs(os.path.dirname(dependencies), exist_ok=True)
    with open(dependencies, "w", encoding="utf-8") as stream:
        json.dump(
            {"Version": "1.2", "Data": {"Source": source, "Includes": [source]}}, stream
        )

print("fake-cl: compiled", source)
print("Microsoft (R) C/C++ Optimizing Compiler Version 19.40.33811 for x64")

record = os.environ.get("CL_STUB_OUTPUT")
if record:
    with open(record, "w", encoding="utf-8") as stream:
        json.dump({"argv": argv, "include": os.environ.get("INCLUDE", "")}, stream)
"""

LIB_STUB = r"""#!/usr/bin/env python3
import os
import sys

for argument in sys.argv[1:]:
    if argument.startswith("/OUT:"):
        path = argument[len("/OUT:"):]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as stream:
            stream.write("fake-static-library")
        print("fake-lib: archived", path)
        break
"""

LINK_STUB = r"""#!/usr/bin/env python3
import os
import sys

for argument in sys.argv[1:]:
    if argument.startswith("/OUT:"):
        path = argument[len("/OUT:"):]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as stream:
            stream.write("MZ-fake-executable")
        print("fake-link: linked", path)
    elif argument.startswith("/IMPLIB:"):
        path = argument[len("/IMPLIB:"):]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as stream:
            stream.write("fake-import-library")
"""

TOOLSETS = {
    "vs2019": "14.29.30133",
    "vs2022": "14.40.33811",
}

SDK_VERSIONS = ("10.0.19041.0", "10.0.22621.0")


class FakeVisualStudio:
    """A synthetic VS layout: two installations, two Windows SDKs, stub tools."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.installs_root = root / "installs"
        self.kits_root = root / "kits"
        self.program_files = root / "pf"
        self.vswhere = self.program_files / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
        # Executable paths per toolset: {"14.40.33811": {"cl": Path, ...}}.
        # On Windows these point at .cmd launchers (CreateProcess cannot run
        # text files); the .exe-named stub files below stay in place for the
        # discovery and validate() existence checks.
        self.tool_launchers: dict[str, dict[str, Path]] = {}

        entries = []
        for name, toolset in TOOLSETS.items():
            bin_dir = self.installs_root / name / "VC" / "Tools" / "MSVC" / toolset / "bin" / "Hostx64" / "x64"
            bin_dir.mkdir(parents=True)
            launchers: dict[str, Path] = {}
            for tool, content in (
                ("cl.exe", CL_STUB),
                ("link.exe", LINK_STUB),
                ("lib.exe", LIB_STUB),
            ):
                stub = bin_dir / tool
                stub.write_text(content)
                stub.chmod(0o755)
                if os.name == "nt":
                    launchers[tool[:-len(".exe")]] = write_stub(bin_dir, tool[:-len(".exe")], content)
            self.tool_launchers[toolset] = launchers
            tools_dir = self.installs_root / name / "VC" / "Tools" / "MSVC" / toolset
            (tools_dir / "include").mkdir(exist_ok=True)
            (tools_dir / "lib" / "x64").mkdir(parents=True, exist_ok=True)
            entries.append(
                {
                    "installationPath": str(self.installs_root / name),
                    "displayName": f"Visual Studio Community {name[-4:]}",
                }
            )

        for version in SDK_VERSIONS:
            for part in ("ucrt", "shared", "um", "winrt", "cppwinrt"):
                (self.kits_root / "Include" / version / part).mkdir(parents=True)
            for part in ("ucrt/x64", "um/x64"):
                (self.kits_root / "Lib" / version / part).mkdir(parents=True)

        self.vswhere.parent.mkdir(parents=True, exist_ok=True)
        vswhere_body = (
            "import json\n"
            f"print(json.dumps({json.dumps(entries)}))\n"
        )
        self.vswhere.write_text("#!/usr/bin/env python3\n" + vswhere_body)
        self.vswhere.chmod(0o755)
        self.vswhere_executable = (
            write_stub(self.vswhere.parent, "vswhere", vswhere_body)
            if os.name == "nt"
            else self.vswhere
        )

    @property
    def locator(self) -> "MsvcLocator":
        from nukebuild.toolchains.msvc import MsvcLocator

        return MsvcLocator(
            program_files=self.program_files,
            windows_kits_root=self.kits_root,
            vswhere_path=self.vswhere_executable,
        )

    def toolchain(self, **kwargs) -> "MsvcToolchain":
        """A ready MSVC toolchain over this fake layout."""
        from nukebuild.toolchains.msvc import MsvcToolchain

        locator = self.locator
        installation = locator.locate()
        launchers = self.tool_launchers[installation.toolset_version]
        if launchers:
            installation = replace(
                installation,
                cl_path=launchers["cl"],
                linker_path=launchers["link"],
                librarian_path=launchers["lib"],
            )
        return MsvcToolchain(installation, locator.find_windows_sdk(), **kwargs)


__all__ = ["CL_STUB", "LIB_STUB", "LINK_STUB", "FakeVisualStudio", "SDK_VERSIONS", "TOOLSETS"]

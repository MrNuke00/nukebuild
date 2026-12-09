from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "validation-report.txt"
CACHE_HOME = ROOT / ".validation-cache"

SECTIONS = ("environment", "build", "cache", "tests", "toolchains")
results: list[tuple[str, str, str]] = []


def record(name: str, status: str, detail: str = "") -> None:
    results.append((status, name, detail.replace("\r", "").strip()))
    print(f"[{status:4}] {name}" + (f" — {detail.strip()}" if detail.strip() else ""))


def run(args: list[str], cwd: Path | None = None, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["NUKEBUILD_HOME"] = str(CACHE_HOME)
    env.setdefault("PYTHONUTF8", "1")
    return subprocess.run(args, cwd=cwd, env=env, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=timeout, check=False)


def nb(*args: str, cwd: Path | None = None, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    scripts_dir = Path(sysconfig.get_path("scripts"))
    candidates = [scripts_dir / ("nukebuild.exe" if os.name == "nt" else "nukebuild"),
                  scripts_dir / "nukebuild"]
    cli = next((str(candidate) for candidate in candidates if candidate.is_file()), None)
    if cli is None:
        cli = shutil.which("nukebuild")
    if cli:
        # The console entry point keeps the project directory off sys.path[0],
        # so its nukebuild.py configuration cannot shadow the installed package.
        return run([cli, *args], cwd=cwd, timeout=timeout)
    # Fallback for environments where the console script directory is not on
    # PATH. Remove the project CWD before importing the package (Python 3.9+).
    bootstrap = ("import sys; from pathlib import Path; cwd=Path.cwd().resolve(); "
                 "sys.path=[p for p in sys.path if p and Path(p).resolve()!=cwd]; "
                 "from nukebuild.cli.main import main; main()")
    return run([sys.executable, "-c", bootstrap, *args], cwd=cwd, timeout=timeout)


def expect(name: str, proc: subprocess.CompletedProcess[str], *, success: bool = True,
           contains: str | None = None) -> bool:
    ok = (proc.returncode == 0) if success else (proc.returncode != 0)
    if contains:
        ok = ok and contains.lower() in proc.stdout.lower()
    record(name, "PASS" if ok else "FAIL", f"exit={proc.returncode}; {proc.stdout[-700:].strip()}")
    return ok


def section_environment() -> None:
    p = nb("--version")
    expect("Installed package version", p, contains="nukebuild")
    p = nb("--help")
    expect("CLI help", p, contains="doctor")
    p = nb("doctor", "--verbose", "--rediscover", cwd=ROOT)
    expect("Environment diagnostics (doctor)", p, contains="toolchain")
    for tool in ("python", "cmake", "ninja", "git"):
        record(f"Host utility: {tool}", "INFO" if shutil.which(tool) else "SKIP",
               shutil.which(tool) or "not found on PATH")


def project(name: str) -> Path:
    return ROOT / "projects" / name


def section_build() -> None:
    cases = [
        ("01-hello", ["build"], True),
        ("02-multi-source", ["build"], True),
        ("03-libraries", ["build"], True),
        ("04-profiles", ["build", "--profile", "debug"], True),
        ("04-profiles", ["build", "--profile", "release"], True),
        ("05-cache", ["configure"], True),
        ("06-paths with spaces", ["build"], True),
    ]
    for name, args, success in cases:
        cwd = project(name)
        p = nb("--rediscover", *args, cwd=cwd)
        expect(f"Build project {name}: {' '.join(args)}", p, success=success)
    # Execute built programs, including an executable linked to static + shared libraries.
    p = nb("run", cwd=project("01-hello"))
    expect("Run hello executable", p, success=True)
    p = nb("run", cwd=project("03-libraries"))
    expect("Run executable linked to static/shared libraries", p, success=True)
    # A second build should be a successful incremental no-op.
    p = nb("build", "-v", cwd=project("01-hello"))
    expect("Incremental no-op build", p, success=True)
    p = nb("build", "-j", "2", cwd=project("02-multi-source"))
    expect("Parallel build (-j 2)", p, success=True)
    # This is an intentional failure project; non-zero is the expected result.
    p = nb("build", cwd=project("07-compile-failure"))
    expect("Compiler failure is reported", p, success=False)
    # Invalid configuration must fail before compilation.
    p = nb("targets", cwd=project("08-invalid-config"))
    expect("Invalid configuration is rejected", p, success=False)


def section_cache() -> None:
    cwd = project("05-cache")
    checks = [
        ("cache list", ["cache", "list"], True),
        ("cache set STRING", ["cache", "set", "TEST_LABEL:STRING=external-validation"], True),
        ("cache get STRING", ["cache", "get", "TEST_LABEL"], True),
        ("cache set PATH", ["cache", "set", f"TEST_ROOT:PATH={ROOT.as_posix()}"], True),
        ("cache set BOOL", ["cache", "set", "TEST_ENABLED:BOOL=ON"], True),
        ("cache list after set", ["cache", "list"], True),
        ("cache unset", ["cache", "unset", "TEST_LABEL"], True),
        ("cache clear", ["cache", "clear"], True),
    ]
    for label, args, success in checks:
        p = nb(*args, cwd=cwd)
        expect(label, p, success=success)
    # Re-open in another process; configure should still work and defaults may reappear.
    p = nb("configure", cwd=cwd)
    expect("Cache/project state survives separate CLI process", p, success=True)


def section_tests() -> None:
    cwd = project("09-test-runner")
    checks = [
        ("Test registration listing", ["test", "--list"], "setup"),
        ("Fixture lifecycle + discovered tests", ["test", "--junit", "Build/test-results.xml"], "passed"),
        ("Label selection", ["test", "-L", "unit"], "passed"),
        ("Regex selection", ["test", "-R", "^unit_"], "passed"),
        ("Regex exclusion", ["test", "-E", "^unit_"], "passed"),
        ("Label exclusion", ["test", "-LE", "^fast$"], "passed"),
        ("Parallel test execution", ["test", "-j", "2"], "passed"),
    ]
    for label, args, token in checks:
        p = nb(*args, cwd=cwd)
        expect(label, p, success=True, contains=token)
    junit = cwd / "Build" / "test-results.xml"
    record("JUnit XML report created", "PASS" if junit.is_file() else "FAIL",
           str(junit) if junit.is_file() else "report file missing")
    failure_cwd = project("11-test-failure")
    failed = nb("test", cwd=failure_cwd)
    expect("Test failure propagates non-zero", failed, success=False)
    marker = failure_cwd / "failure.marker"
    record("Fixture cleanup runs after failed test", "PASS" if not marker.exists() else "FAIL",
           "failure fixture marker removed" if not marker.exists() else "marker still exists")


def section_toolchains() -> None:
    # The diagnostic command is authoritative about availability. Build attempts are
    # intentionally made per adapter; unavailable adapters are skips, not failures.
    p = nb("doctor", "--verbose", "--rediscover", cwd=ROOT)
    output = p.stdout
    record("Toolchain inventory captured", "PASS" if p.returncode == 0 else "FAIL",
           output[-1200:])
    for toolchain in ("gcc", "clang", "msvc", "clang-cl"):
        # Each attempt uses a dedicated tiny project; an unavailable adapter is a skip.
        cwd = project("10-toolchain-probe")
        if toolchain == "clang-cl" and os.name != "nt":
            record("clang-cl configure probe", "SKIP",
                   "clang-cl requires a Windows MSVC/Windows SDK environment; this host is not Windows")
            continue
        proc = nb("--toolchain", toolchain, "configure", cwd=cwd, timeout=90)
        text_out = proc.stdout.lower()
        unavailable = any(s in text_out for s in (
            "not available", "not found", "could not find", "unavailable",
            "requires windows", "no suitable", "unable to locate"))
        if proc.returncode == 0:
            record(f"{toolchain} configure probe", "PASS", proc.stdout[-500:])
            build = nb("--toolchain", toolchain, "build", cwd=cwd, timeout=120)
            expect(f"{toolchain} real compile/link probe", build, success=True)
        elif unavailable:
            record(f"{toolchain} configure probe", "SKIP", proc.stdout[-500:])
        else:
            record(f"{toolchain} configure probe", "FAIL", proc.stdout[-700:])
    # Additional Windows-specific environment hints.
    if os.name == "nt":
        compiler_tools = ("gcc", "g++", "ld", "ar", "ranlib", "clang", "clang-cl", "cl")
    else:
        compiler_tools = ("gcc", "g++", "ld", "ar", "ranlib", "clang", "clang++")
    # A direct C-driver smoke probe is intentionally separate from NukeBuild:
    # 0.1.6 exposes C++ target factories, not a first-class C target API.
    gcc_c = shutil.which("gcc")
    if gcc_c:
        source = ROOT / "probes" / "c_smoke.c"
        try:
            with tempfile.TemporaryDirectory(prefix="gcc-c-probe-", dir=CACHE_HOME) as temp_dir:
                output = Path(temp_dir) / ("c_smoke.obj" if os.name == "nt" else "c_smoke.o")
                probe = run([gcc_c, "-std=c11", "-c", str(source), "-o", str(output)], cwd=ROOT, timeout=30)
                record("GCC C-driver smoke compile (outside NukeBuild API)",
                       "PASS" if probe.returncode == 0 else "FAIL",
                       probe.stdout or str(output))
        except (OSError, subprocess.TimeoutExpired) as exc:
            record("GCC C-driver smoke compile (outside NukeBuild API)", "FAIL", repr(exc))
    else:
        record("GCC C-driver smoke compile (outside NukeBuild API)", "SKIP", "gcc not found")
    for exe in compiler_tools:
        path = shutil.which(exe)
        if not path:
            record(f"Tool identity: {exe}", "SKIP", "not found on PATH")
            continue
        version_args = [path, "-dumpmachine"] if exe in ("gcc", "g++") else [path, "--version"]
        try:
            probe = run(version_args, cwd=ROOT, timeout=15)
            detail = probe.stdout.splitlines()[0] if probe.stdout.splitlines() else f"exit={probe.returncode}"
            record(f"Tool identity: {exe}", "INFO" if probe.returncode == 0 else "FAIL",
                   f"{path}; {detail}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            record(f"Tool identity: {exe}", "FAIL", repr(exc))
    if os.name == "nt":
        for label, names in (("MinGW-w64", ("MINGW_HOME", "MINGW_ROOT", "MINGW_PREFIX")),
                              ("MSYS2", ("MSYS2_ROOT", "MSYS2_HOME"))):
            found = [f"{n}={os.environ[n]}" for n in names if os.environ.get(n)]
            record(f"{label} environment", "INFO" if found else "SKIP",
                   "; ".join(found) or "No related environment variable set; PATH discovery may still work")
        for exe in ("gcc", "g++", "ld", "ar", "ranlib", "clang", "clang-cl", "cl"):
            record(f"Windows tool probe: {exe}", "INFO" if shutil.which(exe) else "SKIP",
                   shutil.which(exe) or "not found on PATH")
    else:
        for exe in ("gcc", "g++", "ld", "ar", "ranlib", "clang", "clang++"):
            record(f"POSIX tool probe: {exe}", "INFO" if shutil.which(exe) else "SKIP",
                   shutil.which(exe) or "not found on PATH")


def write_report() -> None:
    lines = ["NukeBuild External Validation Report", f"Date: {__import__('datetime').datetime.now().astimezone().isoformat()}",
             f"Platform: {platform.platform()}", f"Python: {sys.version.split()[0]}", ""]
    lines.extend(f"[{status}] {name}\n{detail}" for status, name, detail in results)
    counts = {s: sum(1 for r in results if r[0] == s) for s in ("PASS", "FAIL", "SKIP", "INFO")}
    lines += ["", "Summary: " + ", ".join(f"{k}={v}" for k, v in counts.items())]
    REPORT.write_text("\n\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nReport: {REPORT}")
    print("Summary: " + ", ".join(f"{k}={v}" for k, v in counts.items()))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run external validation against the installed NukeBuild package")
    parser.add_argument("--section", choices=("all", *SECTIONS), default="all")
    args = parser.parse_args()
    CACHE_HOME.mkdir(parents=True, exist_ok=True)
    selected = SECTIONS if args.section == "all" else (args.section,)
    actions = {"environment": section_environment, "build": section_build,
               "cache": section_cache, "tests": section_tests, "toolchains": section_toolchains}
    for section in selected:
        print(f"\n=== {section.upper()} ===")
        try:
            actions[section]()
        except Exception as exc:
            record(f"Section {section} terminated", "FAIL", repr(exc))
    write_report()
    return 1 if any(status == "FAIL" for status, _, _ in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())

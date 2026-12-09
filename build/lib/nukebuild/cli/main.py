"""Command-line entry point for NukeBuild.

This module contains argument parsing and dispatch only. Command
implementations live in :mod:`nukebuild.cli.commands` and delegate to the
build engine, keeping the CLI separate from the engine itself
(docs/architecture.md, layering rules).
"""

from __future__ import annotations

import argparse
import sys
from typing import Optional, Sequence

import nukebuild
from nukebuild.cli import commands
from nukebuild.diagnostics.errors import NukeBuildError
from nukebuild.diagnostics.reporting import Console
from nukebuild.ide.registry import environment_identifiers

_TOOLCHAIN_CHOICES = ("msvc", "gcc", "clang", "clang-cl")

# Defaults applied after parsing: options use ``argparse.SUPPRESS`` so that
# ``nukebuild --profile release build`` and ``nukebuild build --profile release``
# both work without the subparser clobbering the root value.
_OPTION_DEFAULTS = {
    "config": None,
    "profile": None,
    "toolchain": None,
    "jobs": None,
    "dry_run": False,
    "no_color": False,
    "verbose": False,
    "quiet": False,
    "define": [],
    "rediscover": False,
}


def _add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="path to the project configuration file (default: discover build.py upwards from the current directory)",
    )
    parser.add_argument(
        "--profile",
        metavar="NAME",
        default=argparse.SUPPRESS,
        help="build profile to use (default: the project's default profile)",
    )
    parser.add_argument(
        "-D", "--define",
        action="append",
        metavar="NAME[:TYPE]=VALUE",
        default=argparse.SUPPRESS,
        help="set or override a persistent project cache variable (repeatable)",
    )
    parser.add_argument(
        "--rediscover",
        action="store_true",
        default=argparse.SUPPRESS,
        help="ignore cached toolchain discovery results and discover the environment again",
    )
    parser.add_argument(
        "--toolchain",
        metavar="ID",
        choices=_TOOLCHAIN_CHOICES,
        default=argparse.SUPPRESS,
        help="toolchain to build with (default: platform default, or the one stored by 'nukebuild configure')",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        metavar="N",
        default=argparse.SUPPRESS,
        help="maximum parallel compile jobs, >= 1 (default: number of CPUs)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=argparse.SUPPRESS,
        help="print the build plan without executing anything",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        default=argparse.SUPPRESS,
        help="disable colored output",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=argparse.SUPPRESS,
        help="show detailed build information",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        default=argparse.SUPPRESS,
        help="only show warnings and errors",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the full ``nukebuild`` argument parser."""
    parser = argparse.ArgumentParser(
        prog="nukebuild",
        description="NukeBuild — a Python-based build system for C++ projects.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"nukebuild {nukebuild.__version__}",
    )
    _add_common_options(parser)
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    # Shared option set for every subcommand (usable after the command name).
    common = argparse.ArgumentParser(add_help=False)
    _add_common_options(common)

    init_parser = subparsers.add_parser(
        "init",
        parents=[common],
        help="create a project or initialize the current directory",
    )
    init_parser.add_argument(
        "path", nargs="?", metavar="PATH",
        help="project directory (use '.' to initialize the current directory)",
    )
    init_parser.add_argument("--name", metavar="NAME", help="project name")
    init_parser.add_argument("--directory", metavar="PATH", help="project destination directory")
    init_parser.add_argument(
        "--template",
        metavar="ID",
        help="project template ID (built-ins: empty, executable, static-library, shared-library; plugins may add more)",
    )
    init_parser.add_argument("--ide", choices=environment_identifiers(), help="generate integration for this IDE (non-interactive mode)")
    init_parser.add_argument(
        "--no-interactive",
        action="store_true",
        help="create the project from command-line options without prompting",
    )

    subparsers.add_parser(
        "configure",
        parents=[common],
        help="resolve and validate the toolchain, then store the selection",
    )

    build_parser_cmd = subparsers.add_parser(
        "build",
        parents=[common],
        help="build targets (incremental, parallel)",
    )
    build_parser_cmd.add_argument(
        "targets",
        nargs="*",
        metavar="TARGET",
        help="targets to build (default: every target in the project)",
    )

    rebuild_parser = subparsers.add_parser(
        "rebuild",
        parents=[common],
        help="build targets, ignoring up-to-date state (no delete first)",
    )
    rebuild_parser.add_argument(
        "targets",
        nargs="*",
        metavar="TARGET",
        help="targets to rebuild (default: every target in the project)",
    )

    subparsers.add_parser(
        "clean",
        parents=[common],
        help="remove generated build artifacts while preserving project cache/configuration",
    )

    run_parser = subparsers.add_parser(
        "run",
        parents=[common],
        help="build (if needed) and run an executable target",
    )
    run_parser.add_argument("target", nargs="?", metavar="TARGET", help="executable target to run (default: the project's default target)")
    run_parser.add_argument(
        "run_args",
        nargs=argparse.REMAINDER,
        metavar="ARGS",
        help="arguments passed to the program; use '--' before them",
    )

    subparsers.add_parser(
        "targets",
        parents=[common],
        help="list the targets defined by the project",
    )

    compdb_parser = subparsers.add_parser(
        "compdb",
        parents=[common],
        help="generate compile_commands.json from the actual build commands",
    )
    compdb_parser.add_argument(
        "--output",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="output path (default: compile_commands.json in the project root)",
    )

    ide_parser = subparsers.add_parser(
        "ide",
        parents=[common],
        help="generate editor/IDE integration files",
    )
    ide_subparsers = ide_parser.add_subparsers(dest="ide_command", metavar="SUBCOMMAND")
    ide_generate = ide_subparsers.add_parser(
        "generate",
        help="generate integration files that invoke the nukebuild CLI",
    )
    ide_generate.add_argument(
        "ide",
        choices=environment_identifiers(),
        help="which integration to generate (registered development environments)",
    )
    ide_generate.add_argument(
        "--force",
        action="store_true",
        help="overwrite existing generated files instead of merging",
    )

    docs_parser = subparsers.add_parser(
        "docs", parents=[common], help="build, open and manage offline documentation"
    )
    docs_subparsers = docs_parser.add_subparsers(dest="docs_command", metavar="SUBCOMMAND")
    docs_build = docs_subparsers.add_parser("build", help="generate the offline HTML documentation site")
    docs_build.add_argument("--scope", choices=("all", "reference", "project"), default="all",
                            help="documentation to generate (default: all)")
    docs_open = docs_subparsers.add_parser("open", help="open generated docs in a browser or source docs in an IDE")
    docs_open.add_argument("--ide", action="store_true", help="open the documentation source folder in an available IDE/file manager")
    docs_subparsers.add_parser("status", help="show generated documentation status")
    docs_subparsers.add_parser("clean", help="remove generated documentation only")

    cache_parser = subparsers.add_parser(
        "cache", parents=[common], help="inspect and manage persistent project cache variables"
    )
    cache_subparsers = cache_parser.add_subparsers(dest="cache_command", metavar="SUBCOMMAND")
    cache_subparsers.add_parser("list", help="list cached variables")
    cache_get = cache_subparsers.add_parser("get", help="print one cached variable")
    cache_get.add_argument("name", metavar="NAME")
    cache_set = cache_subparsers.add_parser("set", help="set NAME[:TYPE]=VALUE")
    cache_set.add_argument("definition", metavar="NAME[:TYPE]=VALUE")
    cache_unset = cache_subparsers.add_parser("unset", help="remove one cached variable")
    cache_unset.add_argument("name", metavar="NAME")
    cache_subparsers.add_parser("clear", help="remove all project cache variables")

    test_parser = subparsers.add_parser(
        "test", parents=[common], help="build and run registered project tests"
    )
    test_parser.add_argument("tests", nargs="*", metavar="TEST", help="test names (default: all tests)")
    test_parser.add_argument("--list", action="store_true", help="list registered tests without running them")
    test_parser.add_argument("--no-build", action="store_true", help="do not build test executable targets before running")
    test_parser.add_argument("--stop-on-failure", action="store_true", help="stop after the first failed test")
    test_parser.add_argument("-R", dest="include_regex", metavar="REGEX", help="run tests whose names match REGEX")
    test_parser.add_argument("-E", dest="exclude_regex", metavar="REGEX", help="exclude tests whose names match REGEX")
    test_parser.add_argument("-L", dest="label_regex", metavar="REGEX", help="run tests with a matching label")
    test_parser.add_argument("-LE", dest="exclude_label_regex", metavar="REGEX", help="exclude tests with a matching label")
    test_parser.add_argument("--junit", metavar="PATH", help="write a JUnit XML test report")

    subparsers.add_parser(
        "doctor",
        parents=[common],
        help="show environment and toolchain diagnostics",
    )

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entry point. Returns a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    for name, default in _OPTION_DEFAULTS.items():
        if not hasattr(args, name):
            setattr(args, name, default)

    if args.jobs is not None and args.jobs < 1:
        parser.error("--jobs must be at least 1")

    if args.command is None:
        parser.print_help()
        return 2

    console = Console(no_color=args.no_color, quiet=args.quiet, verbose=args.verbose)
    handler = commands.COMMANDS[args.command]
    try:
        return handler(args, console)
    except NukeBuildError as error:
        console.error(str(error))
        return 1
    except KeyboardInterrupt:
        console.error("interrupted")
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

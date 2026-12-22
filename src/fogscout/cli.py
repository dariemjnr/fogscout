"""Command line interface: ``fogscout [options] PATH...``"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional, TextIO

from . import __version__
from .checks import CHECKS, CHECKS_BY_NAME, Finding, Options, check_paths

EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fogscout",
        description="Find common mistakes in Battle for Wesnoth maps and "
                    "scenarios before you start the game.",
        epilog="Exit status: 0 if nothing was found, 1 if something was "
               "found, 2 for a usage error.")
    parser.add_argument("paths", nargs="*", metavar="PATH",
                        help="add-on folders, .cfg files or .map files to check "
                             "(default: the current folder)")
    parser.add_argument("--data-dir", metavar="DIR",
                        help="the game's data folder, used to check terrain codes "
                             "and find mainline maps (default: $WESNOTH_DATA_DIR, "
                             "then common install places)")
    parser.add_argument("--disable", metavar="CHECK", action="append", default=[],
                        help="turn off a check; can be given more than once or "
                             "as a comma-separated list")
    parser.add_argument("--errors-only", action="store_true",
                        help="report only problems that stop the game loading")
    parser.add_argument("--format", choices=("text", "json", "github"), default="text",
                        help="output format; github writes annotations for "
                             "GitHub Actions (default: text)")
    parser.add_argument("--exit-zero", action="store_true",
                        help="exit with status 0 even when something is found")
    parser.add_argument("--list-checks", action="store_true",
                        help="list the checks and exit")
    parser.add_argument("--version", action="version",
                        version="%(prog)s " + __version__)
    return parser


def list_checks(out: TextIO, *, as_json: bool = False) -> None:
    if as_json:
        json.dump([{
            "name": check.name,
            "severity": check.severity,
            "summary": check.summary,
        } for check in CHECKS], out, indent=2)
        out.write("\n")
        return

    width = max(len(c.name) for c in CHECKS)
    for check in CHECKS:
        out.write("%-*s  %-7s  %s\n" % (width, check.name, check.severity, check.summary))


def _display_path(path: str) -> str:
    try:
        relative = os.path.relpath(path)
    except ValueError:
        return path
    return path if relative.startswith("..") else relative


def write_text(findings: List[Finding], out: TextIO) -> None:
    for f in findings:
        out.write("%s:%d:%d: %s [%s] %s\n" % (
            _display_path(f.path), f.line, f.column, f.severity, f.check, f.message))
    if findings:
        errors = sum(1 for f in findings if f.severity == "error")
        warnings = len(findings) - errors
        out.write("\n%d error%s, %d warning%s\n" % (
            errors, "" if errors == 1 else "s", warnings, "" if warnings == 1 else "s"))


def write_json(findings: List[Finding], out: TextIO) -> None:
    json.dump([{
        "path": _display_path(f.path),
        "line": f.line,
        "column": f.column,
        "severity": f.severity,
        "check": f.check,
        "message": f.message,
    } for f in findings], out, indent=2)
    out.write("\n")


def _escape_data(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(text: str) -> str:
    return _escape_data(text).replace(":", "%3A").replace(",", "%2C")


def write_github(findings: List[Finding], out: TextIO) -> None:
    for f in findings:
        out.write("::%s file=%s,line=%d,col=%d,title=%s::%s\n" % (
            f.severity, _escape_property(_display_path(f.path).replace(os.sep, "/")),
            f.line, f.column, _escape_property("fogscout " + f.check),
            _escape_data(f.message)))


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_checks:
        list_checks(sys.stdout, as_json=args.format == "json")
        return EXIT_CLEAN

    disabled = set()
    for item in args.disable:
        disabled.update(name.strip() for name in item.split(",") if name.strip())
    unknown = sorted(disabled - set(CHECKS_BY_NAME))
    if unknown:
        parser.error("unknown check: %s (see --list-checks)" % ", ".join(unknown))
    if args.errors_only:
        disabled.update(c.name for c in CHECKS if c.severity != "error")

    paths = args.paths or ["."]
    missing = [p for p in paths if not os.path.exists(p)]
    if missing:
        parser.error("no such file or folder: %s" % ", ".join(missing))
    if args.data_dir and not os.path.isdir(args.data_dir):
        parser.error("--data-dir: no such folder: %s" % args.data_dir)

    project, findings = check_paths(paths, Options(data_dir=args.data_dir, disabled=disabled))
    if args.data_dir and project.data_dir is None:
        parser.error("--data-dir: %s doesn't look like Wesnoth's data folder "
                     "(no core/terrain.cfg in it)" % args.data_dir)
    if project.terrain is None and "unknown-terrain" not in disabled and args.format == "text":
        sys.stderr.write("fogscout: Wesnoth's data folder wasn't found, so terrain codes "
                         "weren't checked (use --data-dir)\n")

    if args.format == "json":
        write_json(findings, sys.stdout)
    elif args.format == "github":
        write_github(findings, sys.stdout)
    else:
        write_text(findings, sys.stdout)
    if findings and not args.exit_zero:
        return EXIT_FINDINGS
    return EXIT_CLEAN

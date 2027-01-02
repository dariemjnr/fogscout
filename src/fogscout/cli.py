"""Command line interface: ``fogscout [options] PATH...``"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Optional, TextIO

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

from . import __version__
from .checks import CHECKS, CHECKS_BY_NAME, Finding, Options, check_paths

EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2
FORMATS = ("text", "json", "github")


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
    parser.add_argument("--disable", metavar="CHECK", action="append",
                        help="turn off a check; can be given more than once or "
                             "as a comma-separated list")
    parser.add_argument("--errors-only", action=argparse.BooleanOptionalAction,
                        help="report only problems that stop the game loading")
    parser.add_argument("--format", choices=FORMATS,
                        help="output format; github writes annotations for "
                             "GitHub Actions (default: text)")
    parser.add_argument("--statistics", action="store_true",
                        help="print a summary of how many findings each check "
                             "produced, most findings first (ignored with --format json and github)")
    parser.add_argument("--exit-zero", action="store_true",
                        help="exit with status 0 even when something is found")
    parser.add_argument("--list-checks", action="store_true",
                        help="list the checks and exit")
    parser.add_argument("--version", action="version",
                        version="%(prog)s " + __version__)
    return parser


def _read_settings(parser: argparse.ArgumentParser) -> dict:
    here = Path.cwd()
    for folder in (here, *here.parents):
        for path in (folder / ".fogscout.toml", folder / "pyproject.toml"):
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8")
                if tomllib is None:
                    if path.name == ".fogscout.toml" or "[tool.fogscout]" in text:
                        sys.stderr.write(f"fogscout: ignoring {path} (settings need Python 3.11+)\n")
                        return {}
                    continue
                settings = tomllib.loads(text)
            except (OSError, ValueError) as exc:
                parser.error(f"{path}: {exc}")
            if path.name == "pyproject.toml":
                tool = settings.get("tool")
                if not isinstance(tool, dict) or "fogscout" not in tool:
                    continue
                settings = tool["fogscout"]
            _validate_settings(parser, path, settings)
            return settings
    return {}


def _validate_settings(parser: argparse.ArgumentParser, path: Path, settings: dict) -> None:
    if not isinstance(settings, dict):
        parser.error(f"{path}: tool.fogscout must be a table")
    for key, value in settings.items():
        if key == "disable":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                parser.error(f"{path}: disable must be a list of check names")
            for name in value:
                if name not in CHECKS_BY_NAME:
                    parser.error(f"{path}: unknown check: {name} (see --list-checks)")
        elif key == "data-dir":
            if not isinstance(value, str) or not value:
                parser.error(f"{path}: data-dir must be a non-empty string")
            settings[key] = str(path.parent / value)
        elif key == "errors-only":
            if not isinstance(value, bool):
                parser.error(f"{path}: errors-only must be true or false")
        elif key == "format":
            if value not in FORMATS:
                parser.error(f"{path}: format must be one of {', '.join(FORMATS)}")
        else:
            parser.error(f"{path}: unknown setting: {key}")


def list_checks(out: TextIO, fmt: str = "text") -> None:
    if fmt == "json":
        json.dump(
            [{"name": c.name, "severity": c.severity, "summary": c.summary} for c in CHECKS],
            out,
            indent=2,
        )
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


def write_text(findings: List[Finding], out: TextIO, statistics: bool = False) -> None:
    for f in findings:
        out.write("%s:%d:%d: %s [%s] %s\n" % (
            _display_path(f.path), f.line, f.column, f.severity, f.check, f.message))
    if statistics and findings:
        counts = {}
        for f in findings:
            counts[f.check] = counts.get(f.check, 0) + 1
        out.write("\nStatistics:\n")
        for check in sorted(counts, key=lambda check: (-counts[check], check)):
            out.write("  %s: %d\n" % (check, counts[check]))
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
    settings = {} if args.list_checks else _read_settings(parser)
    if args.format is None:
        args.format = settings.get("format", "text")
    if args.data_dir is None:
        args.data_dir = settings.get("data-dir")
    if args.errors_only is None:
        args.errors_only = settings.get("errors-only", False)
    if args.disable is None:
        args.disable = settings.get("disable", [])
    if args.list_checks:
        list_checks(sys.stdout, fmt=args.format)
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
        write_text(findings, sys.stdout, statistics=args.statistics)
    if findings and not args.exit_zero:
        return EXIT_FINDINGS
    return EXIT_CLEAN

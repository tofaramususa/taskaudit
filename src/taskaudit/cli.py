"""Command-line entry point: ``taskaudit PATH [PATH ...]``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from taskaudit import __version__
from taskaudit.checks import all_checks, run_checks
from taskaudit.findings import Severity
from taskaudit.report import TaskResult, render_json, render_text
from taskaudit.task import Task


def find_tasks(path: Path) -> list[Path]:
    """A task directory, or every task directory (one holding task.toml) below ``path``."""
    if (path / "task.toml").is_file():
        return [path]
    return sorted(p.parent for p in path.rglob("task.toml") if ".git" not in p.parts)


def _ids(value: str | None) -> set[str] | None:
    return {v.strip() for v in value.split(",") if v.strip()} if value else None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="taskaudit",
        description="Audit coding-agent tasks (Harbor format) for leaks, broken rewards and "
        "exploitable graders before they're used for training or evaluation.",
    )
    parser.add_argument("paths", nargs="*", type=Path, help="task directories, or folders of tasks")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    parser.add_argument(
        "--fail-on",
        choices=[s.label for s in Severity],
        default="error",
        help="exit with status 1 if any finding is at least this severe (default: error)",
    )
    parser.add_argument("--select", help="comma-separated check ids or names to run")
    parser.add_argument("--ignore", help="comma-separated check ids or names to skip")
    parser.add_argument("-v", "--verbose", action="store_true", help="explain why and how to fix")
    parser.add_argument("--no-color", action="store_true")
    parser.add_argument("--list-checks", action="store_true", help="list available checks")
    parser.add_argument("--version", action="version", version=f"taskaudit {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_checks:
        for chk in all_checks():
            print(f"{chk.id}  {chk.name:<28} {chk.severity.label:<8} {chk.summary}")
        return 0
    if not args.paths:
        parser.error("give at least one task directory")

    task_dirs: list[Path] = []
    for path in args.paths:
        if not path.is_dir():
            parser.error(f"not a directory: {path}")
        found = find_tasks(path)
        if not found:
            parser.error(f"no task.toml found in or below {path}")
        task_dirs.extend(found)

    select, ignore = _ids(args.select), _ids(args.ignore)
    results = []
    for task_dir in task_dirs:
        task = Task.load(task_dir)
        results.append(TaskResult(task.name, str(task_dir), run_checks(task, select, ignore)))

    if args.format == "json":
        print(render_json(results))
    else:
        print(render_text(results, verbose=args.verbose, color=False if args.no_color else None))

    threshold = Severity.parse(args.fail_on)
    failed = any(f.severity >= threshold for r in results for f in r.findings)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

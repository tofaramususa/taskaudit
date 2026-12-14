"""Render audit results as text or JSON."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass

from taskaudit import __version__
from taskaudit.findings import Finding, Severity


@dataclass
class TaskResult:
    name: str
    path: str
    findings: list[Finding]

    def count(self, severity: Severity) -> int:
        return sum(1 for f in self.findings if f.severity == severity)


_COLORS = {Severity.ERROR: "31", Severity.WARNING: "33", Severity.INFO: "36"}


def _color(text: str, code: str, enabled: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if enabled else text


def render_text(results: list[TaskResult], verbose: bool = False, color: bool | None = None) -> str:
    if color is None:
        color = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    lines = [f"taskaudit {__version__}"]
    for result in results:
        lines.append("")
        lines.append(_color(result.name, "1", color) + f"  ({result.path})")
        if not result.findings:
            lines.append("  no problems found")
            continue
        for f in result.findings:
            sev = _color(f"{f.severity.label:<7}", _COLORS[f.severity], color)
            loc = f"  {f.location}" if f.location else ""
            lines.append(f"  {sev} {f.check_id} {f.name}{loc}")
            lines.append(f"          {f.message}")
            if verbose:
                lines.append(f"          why: {f.why}")
                lines.append(f"          fix: {f.fix}")
    lines.append("")
    lines.append(summary_line(results))
    return "\n".join(lines)


def summary_line(results: list[TaskResult]) -> str:
    errors = sum(r.count(Severity.ERROR) for r in results)
    warnings = sum(r.count(Severity.WARNING) for r in results)
    infos = sum(r.count(Severity.INFO) for r in results)
    clean = sum(1 for r in results if not any(f.severity >= Severity.WARNING for f in r.findings))
    noun = "task" if len(results) == 1 else "tasks"
    return (
        f"{len(results)} {noun} audited: {errors} errors, {warnings} warnings, {infos} info; "
        f"{clean} with no errors or warnings"
    )


def render_json(results: list[TaskResult]) -> str:
    payload = {
        "taskaudit_version": __version__,
        "tasks": [
            {
                "name": r.name,
                "path": r.path,
                "counts": {s.label: r.count(s) for s in Severity},
                "findings": [f.to_dict() for f in r.findings],
            }
            for r in results
        ],
    }
    return json.dumps(payload, indent=2)

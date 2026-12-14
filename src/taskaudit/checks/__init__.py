"""Check registry.

A check is a function that takes a :class:`~taskaudit.task.Task` and yields
:class:`Hit` objects. The ``@check`` decorator attaches the metadata every
finding needs (id, name, default severity, why it matters, how to fix it), so
check bodies only have to say *where* the problem is.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from taskaudit.findings import Finding, Severity
from taskaudit.task import Task


@dataclass(frozen=True)
class Hit:
    message: str
    path: str | None = None
    line: int | None = None
    severity: Severity | None = None  # overrides the check's default


@dataclass(frozen=True)
class Check:
    id: str
    name: str
    severity: Severity
    summary: str
    why: str
    fix: str
    func: Callable[[Task], Iterable[Hit]]

    def run(self, task: Task) -> list[Finding]:
        return [
            Finding(
                check_id=self.id,
                name=self.name,
                severity=hit.severity or self.severity,
                message=hit.message,
                why=self.why,
                fix=self.fix,
                path=hit.path,
                line=hit.line,
            )
            for hit in self.func(task)
        ]


REGISTRY: list[Check] = []


def check(id: str, name: str, severity: Severity, summary: str, why: str, fix: str):
    def register(func: Callable[[Task], Iterable[Hit]]) -> Callable[[Task], Iterable[Hit]]:
        if any(c.id == id for c in REGISTRY):
            raise ValueError(f"duplicate check id {id}")
        REGISTRY.append(Check(id, name, severity, summary, why, fix, func))
        return func

    return register


def all_checks() -> list[Check]:
    from taskaudit.checks import static  # noqa: F401  (registers checks on import)

    return sorted(REGISTRY, key=lambda c: c.id)


def run_checks(
    task: Task, select: set[str] | None = None, ignore: set[str] | None = None
) -> list[Finding]:
    findings: list[Finding] = []
    for chk in all_checks():
        if select and chk.id not in select and chk.name not in select:
            continue
        if ignore and (chk.id in ignore or chk.name in ignore):
            continue
        findings.extend(chk.run(task))
    findings.sort(key=lambda f: (-f.severity, f.check_id, f.path or "", f.line or 0))
    return findings

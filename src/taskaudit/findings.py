"""Finding and severity types shared by every check."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import IntEnum


class Severity(IntEnum):
    """How bad a finding is. Higher is worse."""

    INFO = 1
    WARNING = 2
    ERROR = 3

    @property
    def label(self) -> str:
        return self.name.lower()

    @classmethod
    def parse(cls, value: str) -> Severity:
        try:
            return cls[value.upper()]
        except KeyError:
            raise ValueError(f"unknown severity: {value!r}") from None


@dataclass(frozen=True)
class Finding:
    """One problem a check found in a task.

    ``why`` explains what goes wrong in training or evaluation if the task
    ships as-is; ``fix`` says what to change.
    """

    check_id: str
    name: str
    severity: Severity
    message: str
    why: str
    fix: str
    path: str | None = None
    line: int | None = None

    @property
    def location(self) -> str:
        if self.path is None:
            return ""
        return f"{self.path}:{self.line}" if self.line else self.path

    def to_dict(self) -> dict:
        data = asdict(self)
        data["severity"] = self.severity.label
        return data

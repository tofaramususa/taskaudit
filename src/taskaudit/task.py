"""Load a Harbor-format task directory.

Layout (https://docs.harborframework.com/tasks/overview)::

    my-task/
    ├── instruction.md
    ├── task.toml
    ├── environment/      Dockerfile, docker-compose.yaml, or [environment].docker_image
    ├── solution/solve.sh optional; the oracle can't run without it
    └── tests/test.sh     writes /logs/verifier/reward.txt or reward.json
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# Files larger than this are skipped when reading text; they are almost never
# hand-written task content and would slow every check down.
MAX_TEXT_BYTES = 1_000_000


@dataclass
class Task:
    root: Path
    config: dict = field(default_factory=dict)
    config_error: str | None = None

    @classmethod
    def load(cls, root: str | Path) -> Task:
        root = Path(root).resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"task directory not found: {root}")
        task = cls(root=root)
        toml_path = root / "task.toml"
        if toml_path.is_file():
            try:
                task.config = tomllib.loads(toml_path.read_text(encoding="utf-8"))
            except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
                task.config_error = str(exc)
        return task

    @property
    def name(self) -> str:
        return self.config.get("task", {}).get("name") or self.root.name

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def section(self, name: str) -> dict:
        value = self.config.get(name, {})
        return value if isinstance(value, dict) else {}

    def read(self, relpath: str) -> str | None:
        path = self.root / relpath
        return read_text(path) if path.is_file() else None

    def files(self, subdir: str) -> list[Path]:
        """All regular files under ``subdir``, sorted, skipping .git internals."""
        base = self.root / subdir
        if not base.is_dir():
            return []
        return sorted(
            p for p in base.rglob("*") if p.is_file() and ".git" not in p.relative_to(base).parts
        )

    def text_files(self, subdir: str) -> list[tuple[Path, str]]:
        out = []
        for path in self.files(subdir):
            text = read_text(path)
            if text is not None:
                out.append((path, text))
        return out


def read_text(path: Path) -> str | None:
    """Read a file as UTF-8 text, or return None for binary or huge files."""
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None

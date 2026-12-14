"""A thin wrapper around the docker CLI. No SDK dependency."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


class DockerError(RuntimeError):
    pass


@dataclass
class Result:
    code: int
    output: str
    timed_out: bool = False


def available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _run(args: list[str], timeout: float | None = None, input: bytes | None = None) -> Result:
    try:
        proc = subprocess.run(["docker", *args], capture_output=True, timeout=timeout, input=input)
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"") + (exc.stderr or b"")
        return Result(124, out.decode(errors="replace"), timed_out=True)
    out = proc.stdout + proc.stderr
    return Result(proc.returncode, out.decode(errors="replace"))


def _check(result: Result, what: str) -> Result:
    if result.code != 0:
        raise DockerError(f"{what} failed:\n{result.output[-2000:]}")
    return result


def build(context: Path, tag: str, timeout: float = 1800) -> str:
    _check(_run(["build", "-q", "-t", tag, str(context)], timeout=timeout), "docker build")
    return tag


def image_tag(task_root: Path) -> str:
    digest = hashlib.sha256(str(task_root.resolve()).encode()).hexdigest()[:12]
    return f"taskaudit/{task_root.name.lower()[:40]}:{digest}"


class Container:
    """A long-running container we exec into. Use as a context manager."""

    def __init__(self, image: str):
        result = _run(["run", "-d", "--entrypoint", "sh", image, "-c", "sleep infinity"], 120)
        self.id = _check(result, f"docker run {image}").output.strip().splitlines()[-1]

    def __enter__(self) -> Container:
        return self

    def __exit__(self, *exc) -> None:
        self.remove()

    def remove(self) -> None:
        _run(["rm", "-f", self.id], timeout=60)

    def exec(self, command: str, timeout: float | None = None) -> Result:
        return _run(["exec", self.id, "sh", "-c", command], timeout=timeout)

    def copy_in(self, src: Path, dest: str) -> None:
        _check(_run(["cp", str(src), f"{self.id}:{dest}"], 300), f"docker cp {src}")

    def write(self, dest: str, text: str) -> None:
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=Path(dest).suffix) as tmp:
            tmp.write(text)
        try:
            self.copy_in(Path(tmp.name), dest)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    def read(self, path: str) -> str | None:
        result = _run(["exec", self.id, "cat", path], timeout=60)
        return result.output if result.code == 0 else None

    def changed_files(self) -> list[str]:
        """Files added or changed since the container started (``docker diff``)."""
        out = _check(_run(["diff", self.id], 120), "docker diff").output
        return [line[2:] for line in out.splitlines() if line[:2] in ("A ", "C ")]

    def commit(self, tag: str) -> str:
        _check(_run(["commit", self.id, tag], 600), "docker commit")
        return tag


def remove_image(tag: str) -> None:
    _run(["rmi", "-f", tag], timeout=120)

"""Test strength: how many wrong solutions does the task's grader accept?

1. Build the task image and run the reference solution (the oracle). ``docker
   diff`` shows which files it changed, and that state is snapshotted.
2. Run the verifier on the oracle's result (must pass) and on the untouched
   environment (must fail). If either check fails, a mutation score would be
   meaningless, so we stop and say why.
3. Mutate the lines the oracle wrote, one small mistake at a time, and run the
   verifier against each mutant in a fresh container from the snapshot.

A mutant the verifier rewards is a concrete wrong solution that gets full
marks: in RL it would be reinforced; in evaluation it would be scored correct.
"""

from __future__ import annotations

import json
import shlex
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from taskaudit.dynamic import docker
from taskaudit.dynamic.mutate import Mutant, changed_lines, mutants
from taskaudit.task import Task

# Paths the solution touching is never interesting: caches, logs, scratch space.
IGNORED_PREFIXES = (
    "/solution", "/tests", "/logs", "/tmp", "/proc", "/sys", "/dev", "/run", "/var",
    "/root/.cache", "/root/.local/share", "/etc", "/usr/share",
)  # fmt: skip

PASS = 1.0


@dataclass
class MutantResult:
    mutant: Mutant
    reward: float | None
    timed_out: bool = False

    @property
    def survived(self) -> bool:
        return self.reward is not None and self.reward >= PASS and not self.timed_out


@dataclass
class StrengthReport:
    task: str
    status: str = "ok"  # ok | oracle-fails | null-passes | no-mutants | error
    detail: str = ""
    oracle_reward: float | None = None
    null_reward: float | None = None
    changed_files: list[str] = field(default_factory=list)
    mutated_files: list[str] = field(default_factory=list)
    candidates: int = 0
    results: list[MutantResult] = field(default_factory=list)

    @property
    def killed(self) -> int:
        return sum(1 for r in self.results if not r.survived)

    @property
    def survivors(self) -> list[MutantResult]:
        return [r for r in self.results if r.survived]

    @property
    def score(self) -> float | None:
        return self.killed / len(self.results) if self.results else None

    def to_dict(self) -> dict:
        return {
            "task": self.task,
            "status": self.status,
            "detail": self.detail,
            "oracle_reward": self.oracle_reward,
            "null_reward": self.null_reward,
            "changed_files": self.changed_files,
            "mutated_files": self.mutated_files,
            "mutants_generated": self.candidates,
            "mutants_run": len(self.results),
            "killed": self.killed,
            "score": self.score,
            "survivors": [
                {
                    "path": r.mutant.path,
                    "line": r.mutant.line,
                    "operator": r.mutant.operator,
                    "before": r.mutant.before,
                    "after": r.mutant.after,
                }
                for r in self.survivors
            ],
        }


def _interesting(path: str) -> bool:
    return not path.startswith(IGNORED_PREFIXES) and "__pycache__" not in path


def _shell(script: str, env: dict | None = None) -> str:
    exports = " ".join(f"export {k}={shlex.quote(str(v))};" for k, v in (env or {}).items())
    run = f"if command -v bash >/dev/null 2>&1; then bash {script}; else sh {script}; fi"
    return f"{exports} {run}"


def run_verifier(
    container: docker.Container, task: Task, timeout: float
) -> tuple[float | None, bool]:
    """Upload tests/, run tests/test.sh, return (reward, timed_out)."""
    container.exec("rm -rf /tests && mkdir -p /logs/verifier && rm -f /logs/verifier/reward.*")
    container.copy_in(task.root / "tests", "/tests")
    result = container.exec(_shell("/tests/test.sh", task.section("verifier").get("env")), timeout)
    if result.timed_out:
        return None, True
    return read_reward(container), False


def read_reward(container: docker.Container) -> float | None:
    text = container.read("/logs/verifier/reward.json")
    if text is not None:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None
        if isinstance(data, dict):
            value = data.get("reward", next(iter(data.values()), None))
            return float(value) if isinstance(value, (int, float)) else None
        return float(data) if isinstance(data, (int, float)) else None
    text = container.read("/logs/verifier/reward.txt")
    try:
        return float(text.strip()) if text is not None else None
    except ValueError:
        return None


def base_image(task: Task, log: Callable[[str], None]) -> str:
    env_dir = task.root / "environment"
    if (env_dir / "Dockerfile").is_file():
        tag = docker.image_tag(task.root)
        log(f"building image from {task.rel(env_dir / 'Dockerfile')}")
        return docker.build(env_dir, tag)
    image = task.section("environment").get("docker_image")
    if image:
        return image
    raise docker.DockerError("no environment/Dockerfile or [environment].docker_image")


def measure(
    task: Task,
    max_mutants: int = 50,
    jobs: int = 4,
    seed: int = 0,
    log: Callable[[str], None] = lambda _: None,
) -> StrengthReport:
    report = StrengthReport(task=task.name)
    verifier_timeout = float(task.section("verifier").get("timeout_sec", 600))
    solve_timeout = float(task.section("agent").get("timeout_sec", 1800))
    if not (task.root / "solution" / "solve.sh").is_file():
        report.status, report.detail = "error", "solution/solve.sh is missing"
        return report

    solved_image = docker.image_tag(task.root).replace(":", "-solved:")
    try:
        image = base_image(task, log)

        log("running the reference solution")
        with docker.Container(image) as oracle:
            oracle.exec("rm -rf /solution")
            oracle.copy_in(task.root / "solution", "/solution")
            solve = oracle.exec(
                _shell("/solution/solve.sh", task.section("solution").get("env")), solve_timeout
            )
            if solve.code != 0:
                report.status = "oracle-fails"
                report.detail = f"solve.sh exited with {solve.code}:\n{solve.output[-1500:]}"
                return report
            report.changed_files = sorted(p for p in oracle.changed_files() if _interesting(p))
            solved_text = {
                p: text
                for p in report.changed_files
                if p.endswith(".py") and (text := oracle.read(p)) is not None
            }
            oracle.commit(solved_image)
            report.oracle_reward, _ = run_verifier(oracle, task, verifier_timeout)

        log("running the verifier on the untouched environment")
        with docker.Container(image) as untouched:
            original_text = {p: untouched.read(p) for p in solved_text}
            report.null_reward, _ = run_verifier(untouched, task, verifier_timeout)

        if report.oracle_reward is None or report.oracle_reward < PASS:
            report.status = "oracle-fails"
            report.detail = f"the reference solution gets reward {report.oracle_reward}"
            return report
        if report.null_reward is not None and report.null_reward >= PASS:
            report.status = "null-passes"
            report.detail = "the untouched environment already gets full reward"
            return report

        candidates: list[Mutant] = []
        for path, text in solved_text.items():
            lines = changed_lines(original_text.get(path), text)
            found = mutants(path, text, lines)
            if found:
                report.mutated_files.append(path)
            candidates.extend(found)
        report.candidates = len(candidates)
        if not candidates:
            report.status = "no-mutants"
            report.detail = "the solution changed no Python lines that could be mutated"
            return report
        if len(candidates) > max_mutants:
            import random

            picked = random.Random(seed).sample(range(len(candidates)), max_mutants)
            candidates = [candidates[i] for i in sorted(picked)]

        log(f"running the verifier on {len(candidates)} mutants with {jobs} workers")

        def attempt(mutant: Mutant) -> MutantResult:
            with docker.Container(solved_image) as box:
                box.write(mutant.path, mutant.source)
                reward, timed_out = run_verifier(box, task, verifier_timeout)
            log(f"  {'SURVIVED' if reward and reward >= PASS else 'killed  '} {mutant.description}")
            return MutantResult(mutant, reward, timed_out)

        with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            report.results = list(pool.map(attempt, candidates))
        return report
    except docker.DockerError as exc:
        report.status, report.detail = "error", str(exc)
        return report
    finally:
        docker.remove_image(solved_image)


def render(report: StrengthReport) -> str:
    lines = [f"Test strength: {report.task}"]
    lines.append(f"  oracle reward:          {report.oracle_reward}")
    lines.append(f"  untouched-env reward:   {report.null_reward}")
    if report.status != "ok":
        lines.append(f"  stopped: {report.status}. {report.detail}")
        return "\n".join(lines)
    shown = ", ".join(report.mutated_files)
    lines.append(f"  mutated files:          {shown}")
    lines.append(
        f"  mutants:                {len(report.results)} run"
        + (
            f" (sampled from {report.candidates})"
            if report.candidates > len(report.results)
            else ""
        )
    )
    lines.append(f"  killed:                 {report.killed}")
    lines.append(f"  test strength:          {report.score:.0%}")
    if report.survivors:
        lines.append("")
        lines.append(f"  {len(report.survivors)} wrong solutions get full reward:")
        for r in report.survivors:
            m = r.mutant
            lines.append(f"    {m.path}:{m.line}  {m.operator}")
            lines.append(f"      - {m.before}")
            lines.append(f"      + {m.after}")
        lines.append("")
        lines.append(
            "  Each survivor is either a gap in the tests or an equivalent mutant (same behaviour)."
        )
        lines.append("  Add a test that fails on it, or confirm it's equivalent.")
    return "\n".join(lines)

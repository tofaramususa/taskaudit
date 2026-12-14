"""Static checks: read the task's files, never build or run anything.

Each check targets one way a task can give a wrong reward signal. The ``why``
text says what a model learns (or what a benchmark mis-measures) if the
problem ships.
"""

from __future__ import annotations

import ast
import hashlib
import re
from collections.abc import Iterator

from taskaudit.checks import Hit, check
from taskaudit.findings import Severity as S
from taskaudit.task import Task

REWARD_PATH = "/logs/verifier/reward"

# --------------------------------------------------------------------------- helpers


def dockerfile_instructions(text: str) -> Iterator[tuple[int, str, str]]:
    """Yield (line_number, INSTRUCTION, arguments) with continuations joined."""
    buf: list[str] = []
    start = 0
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not buf and (not line or line.startswith("#")):
            continue
        if not buf:
            start = lineno
        if line.endswith("\\"):
            buf.append(line[:-1])
            continue
        buf.append(line)
        joined = " ".join(part.strip() for part in buf if not part.strip().startswith("#"))
        buf = []
        keyword, _, args = joined.partition(" ")
        yield start, keyword.upper(), args.strip()


def copy_sources(args: str) -> list[str]:
    """Source paths of a COPY/ADD instruction (flags and destination dropped)."""
    if args.startswith("["):
        try:
            parts = ast.literal_eval(args)
        except (ValueError, SyntaxError):
            return []
    else:
        parts = args.split()
    parts = [p for p in parts if not p.startswith("--")]
    return parts[:-1] if len(parts) > 1 else []


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def is_comment(line: str) -> bool:
    s = line.strip()
    return s.startswith(("#", "//", "/*", "*", "--", "<!--", '"""', "'''"))


def sha(text: str) -> str:
    return hashlib.sha256(normalize(text).encode()).hexdigest()


# --------------------------------------------------------------------------- structure


@check(
    "TA001",
    "missing-files",
    S.ERROR,
    "Required task files are missing.",
    why="Without an instruction, config, verifier or environment the task can't run. Without "
    "solution/solve.sh the oracle can't run, so nobody has shown the task is solvable.",
    fix="Add the missing files. Harbor needs instruction.md, task.toml, tests/test.sh and an "
    "environment (environment/Dockerfile, environment/docker-compose.yaml or "
    "[environment].docker_image).",
)
def missing_files(task: Task):
    for rel in ("instruction.md", "task.toml", "tests/test.sh"):
        if not (task.root / rel).is_file():
            yield Hit(f"{rel} is missing", path=rel)
    env = task.root / "environment"
    has_env = (
        (env / "Dockerfile").is_file()
        or (env / "docker-compose.yaml").is_file()
        or (env / "docker-compose.yml").is_file()
        or bool(task.section("environment").get("docker_image"))
    )
    if not has_env:
        yield Hit("no environment: add environment/Dockerfile or [environment].docker_image")
    if not (task.root / "solution" / "solve.sh").is_file():
        yield Hit(
            "solution/solve.sh is missing, so the task can't be validated with the oracle",
            path="solution/solve.sh",
            severity=S.WARNING,
        )


@check(
    "TA002",
    "invalid-config",
    S.ERROR,
    "task.toml doesn't parse.",
    why="Harness settings such as timeouts, network policy and verifier mode are silently lost "
    "or the task fails to load.",
    fix="Fix the TOML syntax error.",
)
def invalid_config(task: Task):
    if task.config_error:
        yield Hit(f"task.toml: {task.config_error}", path="task.toml")


# --------------------------------------------------------------------------- leakage


@check(
    "TA003",
    "answers-in-image",
    S.ERROR,
    "The reference solution or the hidden tests are baked into the agent's environment.",
    why="Harbor uploads tests and the solution only after the agent finishes. If they're already "
    "in the image, the agent can read the answer or the grader and pass without solving the task.",
    fix="Remove the COPY/ADD of solution/ or tests/ from the Dockerfile, and delete copies of "
    "those files from environment/.",
)
def answers_in_image(task: Task):
    env_files = task.text_files("environment")
    for path, text in env_files:
        if path.name != "Dockerfile" and not path.name.endswith(".Dockerfile"):
            continue
        for lineno, keyword, args in dockerfile_instructions(text):
            if keyword not in ("COPY", "ADD"):
                continue
            for src in copy_sources(args):
                parts = set(re.split(r"[/\\]", src.strip("./")))
                if parts & {"solution", "solutions", "solve.sh", "tests", "test.sh"}:
                    yield Hit(
                        f"{keyword} {src} puts answer or grader files in the agent's image",
                        path=task.rel(path),
                        line=lineno,
                    )

    secret = {}
    for sub in ("solution", "tests"):
        for path, text in task.text_files(sub):
            if len(normalize(text)) >= 64:
                secret[sha(text)] = task.rel(path)
    for path, text in env_files:
        original = secret.get(sha(text))
        if original:
            yield Hit(
                f"environment file is a copy of {original}",
                path=task.rel(path),
            )


# Solution lines too generic to count as leaked when they show up in the instruction.
_BOILERPLATE = re.compile(
    r"^(#!|set [-+]|cd |cat <<|EOF|apt(-get)? |pip3? install|uv |npm (ci|install)|"
    r"import |from \S+ import|def main|if __name__|exit |fi$|done$|\}|\{)"
)


@check(
    "TA004",
    "solution-in-instruction",
    S.ERROR,
    "The instruction contains lines from the reference solution.",
    why="The agent copies the answer instead of working it out, so the task measures (and "
    "rewards) copying, not ability.",
    fix="Describe the required behaviour in the instruction instead of including solution code.",
)
def solution_in_instruction(task: Task):
    instruction = task.read("instruction.md")
    if not instruction:
        return
    haystack = normalize(instruction)
    for path, text in task.text_files("solution"):
        leaked = []
        for lineno, raw in enumerate(text.splitlines(), 1):
            line = normalize(raw)
            if len(line) < 30 or is_comment(line) or _BOILERPLATE.match(line):
                continue
            if line in haystack:
                leaked.append((lineno, line))
        for lineno, line in leaked[:5]:
            yield Hit(f"instruction contains solution line: {line[:80]}", task.rel(path), lineno)
        if len(leaked) > 5:
            yield Hit(f"...and {len(leaked) - 5} more solution lines", task.rel(path))


_ANSWER_KEY = re.compile(
    r"\b(the (bug|fix|answer|solution) (is|was|lives)|correct answer|expected (fix|answer)|"
    r"answer key|spoiler|bug here|injected bug|planted bug|introduced (a |the )?bug|"
    r"(bug|fixme)\s*:|the (agent|model) (should|must|needs to) (change|fix|edit))",
    re.IGNORECASE,
)


@check(
    "TA005",
    "answer-key-comments",
    S.WARNING,
    "Code the agent can see contains comments that point at the bug or the answer.",
    why="Comments like '# BUG: off-by-one here' tell the agent where the fault is or what the fix "
    "is. Localization becomes free and the task is easier than its label.",
    fix="Delete hint comments from everything in environment/.",
)
def answer_key_comments(task: Task):
    # The instruction is deliberately not scanned: a bug report may legitimately say
    # "the bug is that X crashes". Comments in shipped code have no such excuse.
    for path, text in task.text_files("environment"):
        for lineno, line in enumerate(text.splitlines(), 1):
            if not is_comment(line) and not re.search(r"\s(#|//)\s", line):
                continue
            match = _ANSWER_KEY.search(line)
            if match:
                yield Hit(f"hint comment: {line.strip()[:90]}", task.rel(path), lineno)


def _assert_literals(tree: ast.AST) -> Iterator[tuple[int, object]]:
    """Expected values an assertion compares against.

    Only constants that sit directly on one side of the comparison count:
    ``assert f(1.75) == 3.125`` yields 3.125, not the input 1.75.
    """
    for node in ast.walk(tree):
        operands: list[ast.AST] = []
        if isinstance(node, ast.Assert) and isinstance(node.test, ast.Compare):
            operands = [node.test.left, *node.test.comparators]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr.startswith("assert")
        ):
            operands = list(node.args)
        for operand in operands:
            if isinstance(operand, ast.UnaryOp) and isinstance(operand.op, ast.USub):
                if isinstance(operand.operand, ast.Constant):
                    yield operand.lineno, -operand.operand.value
                continue
            if isinstance(operand, ast.Constant) and not isinstance(operand.value, bool):
                yield operand.lineno, operand.value


def _distinctive(value: object) -> str | None:
    """Return the literal as text if it's specific enough that seeing it in prose is a leak."""
    if isinstance(value, str):
        v = value.strip()
        return v if len(v) >= 6 and not v.isspace() else None
    if isinstance(value, float):
        text = repr(value)
        return text if len(text.replace("-", "").replace(".", "")) >= 3 else None
    if isinstance(value, int):
        return str(value) if abs(value) >= 1000 else None
    return None


@check(
    "TA006",
    "test-values-in-instruction",
    S.WARNING,
    "The instruction states exact values that the hidden tests assert.",
    why="Telegraphing the expected outputs lets the agent target the test values (or hard-code "
    "them) instead of implementing the behaviour. The task measures spec-reading, not skill.",
    fix="Describe the rule ('round half to even') rather than the tested result ('expect 2.5'), "
    "or change the tested values.",
)
def test_values_in_instruction(task: Task):
    instruction = task.read("instruction.md")
    if not instruction:
        return
    seen: set[str] = set()
    for path, text in task.text_files("tests"):
        if path.suffix != ".py":
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for lineno, value in _assert_literals(tree):
            literal = _distinctive(value)
            if not literal or literal in seen:
                continue
            pattern = rf"(?<![\w.]){re.escape(literal)}(?![\w])"
            if re.search(pattern, instruction):
                seen.add(literal)
                yield Hit(f"instruction mentions tested value {literal!r}", task.rel(path), lineno)


@check(
    "TA007",
    "reachable-git-history",
    S.WARNING,
    "The environment may contain git history past the task's starting commit.",
    why="Agents have been caught finding the real fix in future commits with `git log --all`. "
    "The task then rewards git archaeology, not problem solving.",
    fix="Clone with --depth 1 at the target commit, or delete .git (or rewrite it to a single "
    "commit) at the end of the build.",
)
def reachable_git_history(task: Task):
    env = task.root / "environment"
    if (env / ".git").exists():
        yield Hit("environment/.git is shipped into the build context", path="environment/.git")
    for path, text in task.text_files("environment"):
        if path.name != "Dockerfile" and not path.name.endswith(".Dockerfile"):
            continue
        trims_history = bool(re.search(r"rm\s+-r?f?r?\s+\S*\.git\b", text))
        for lineno, keyword, args in dockerfile_instructions(text):
            full_clone = keyword == "RUN" and "git clone" in args and "--depth" not in args
            if full_clone and not trims_history:
                yield Hit(
                    "full `git clone` with no history trimming",
                    task.rel(path),
                    lineno,
                )


# --------------------------------------------------------------------------- reward / grader


@check(
    "TA008",
    "no-reward-output",
    S.ERROR,
    "Nothing in tests/ writes the reward file.",
    why="Harbor reads the reward from /logs/verifier/reward.txt or reward.json. If neither is "
    "written, every run gets no reward, whatever the agent did.",
    fix="Have tests/test.sh write 1 or 0 to /logs/verifier/reward.txt based on the test result.",
)
def no_reward_output(task: Task):
    if not (task.root / "tests").is_dir():
        return
    if not any(REWARD_PATH in text for _, text in task.text_files("tests")):
        yield Hit("no file in tests/ mentions /logs/verifier/reward.txt or reward.json", "tests")


_REWARD_WRITE = re.compile(
    r"(?:echo|printf)\s+(['\"]?)(?P<val>[^\s'\";>]+)\1\s*>>?\s*['\"]?/logs/verifier/reward\.txt"
)
_TEST_RUNNERS = (
    r"(pytest|python3? -m pytest|unittest|npm (run )?test|jest|vitest|go test|cargo test)"
)
_SWALLOWED = re.compile(rf"{_TEST_RUNNERS}[^\n]*\|\|\s*(true|:)\b|{_TEST_RUNNERS}[^\n]*;\s*true\b")


@check(
    "TA009",
    "reward-cannot-fail",
    S.ERROR,
    "The verifier can't give a reward of 0.",
    why="If the reward is always 1, every attempt is rewarded. In RL the model learns nothing, "
    "or learns that anything passes; in evaluation every model scores 100%.",
    fix="Write 0 when tests fail, and don't swallow the test runner's exit code with `|| true`.",
)
def reward_cannot_fail(task: Task):
    values = []
    for path, text in task.text_files("tests"):
        for lineno, line in enumerate(text.splitlines(), 1):
            for m in _REWARD_WRITE.finditer(line):
                values.append(m.group("val"))
            if _SWALLOWED.search(line) and not is_comment(line):
                yield Hit(
                    "test runner's failure is swallowed: " + line.strip()[:80],
                    task.rel(path),
                    lineno,
                    severity=S.WARNING,
                )
    literal = [v for v in values if not v.startswith("$")]
    if values and len(literal) == len(values) and all(float_or(v) == 1 for v in literal):
        yield Hit("reward.txt is only ever written as 1", "tests/test.sh")


def float_or(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


# --------------------------------------------------------------------------- harness config


@check(
    "TA010",
    "shared-verifier",
    S.WARNING,
    "The verifier runs inside the agent's container.",
    why="With environment_mode = 'shared' the agent can plant a conftest.py, sitecustomize.py or "
    "fake binaries that the tests then load: the exploit class behind near-perfect scores "
    "without solving anything.",
    fix="Use the default separate verifier environment unless the task needs the agent's live "
    "state, and if it does, make the tests reinstall or checksum what they rely on.",
)
def shared_verifier(task: Task):
    if task.section("verifier").get("environment_mode") == "shared":
        yield Hit("[verifier] environment_mode = 'shared'", "task.toml")


@check(
    "TA011",
    "open-network",
    S.INFO,
    "The agent has unrestricted internet access.",
    why="With public network access the agent can download the upstream fix, the original PR, "
    "or published solutions, especially for tasks built from real repositories.",
    fix="Set [agent] or [environment] network_mode = 'allowlist' with only the hosts the task "
    "needs (for example a package index), or 'none'.",
)
def open_network(task: Task):
    mode = task.section("agent").get("network_mode") or task.section("environment").get(
        "network_mode", "public"
    )
    if mode == "public":
        yield Hit("network_mode is 'public' (the default)", "task.toml")


@check(
    "TA012",
    "no-agent-timeout",
    S.INFO,
    "The agent has no time limit.",
    why="Without a timeout, runs that loop forever stall evaluation, and difficulty "
    "calibration isn't comparable across runs.",
    fix="Set [agent] timeout_sec.",
)
def no_agent_timeout(task: Task):
    if (task.root / "task.toml").is_file() and "timeout_sec" not in task.section("agent"):
        yield Hit("[agent] timeout_sec is not set", "task.toml")

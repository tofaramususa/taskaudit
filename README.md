# taskaudit

**Pre-ship audits for coding-agent tasks and RL environments.** `taskaudit` finds the ways a task can give a wrong reward signal before the task is used to train or evaluate a model. It does two things:

- **`taskaudit strength`** measures **how many wrong solutions your tests accept**. It runs the reference solution in Docker, introduces small bugs into the code it wrote, and runs your verifier on each one. Every bug that still gets full reward is a concrete wrong solution your grader would reinforce.
- **`taskaudit check`** runs fast static checks for leaked answers, graders that can't fail, verifiers the agent can tamper with, and reachable git history.

```console
$ taskaudit strength tests/fixtures/weak-tests-task
Test strength: examples/median-weak-tests
  oracle reward:          1.0
  untouched-env reward:   0.0
  mutated files:          /app/stats.py
  mutants:                13 run
  killed:                 11
  test strength:          85%

  2 wrong solutions get full reward:
    /app/stats.py:3  skip `raise`
      - raise ValueError("median() of an empty list")
      + pass
    /app/stats.py:7  return `None`
      - return ordered[mid]
      + return None
```

The tests in that example only check one even-length list. The report shows exactly what they miss: an empty list and odd-length lists. The same task with [thorough tests](tests/fixtures/clean-task/tests/test_stats.py) scores 100%.

```console
$ taskaudit tests/fixtures/leaky-task
taskaudit 0.2.0

examples/leaky-median  (tests/fixtures/leaky-task)
  error   TA003 answers-in-image  environment/Dockerfile:6
          COPY solution/solve.sh puts answer or grader files in the agent's image
  error   TA004 solution-in-instruction  solution/solve.sh:9
          instruction contains solution line: return (ordered[mid - 1] + ordered[mid]) / 2
  error   TA009 reward-cannot-fail  tests/test.sh
          reward.txt is only ever written as 1
  warning TA005 answer-key-comments  environment/app/stats.py:3
          hint comment: # BUG: even-length lists return the upper middle value
  ...
```

## Why this exists

In reinforcement learning on code, **the task's tests are the reward**. A broken task doesn't just score one model wrongly. At training scale it teaches the model the wrong lesson.

The problem is real and well documented:

- **Weak tests let wrong answers pass.** UTBoost found 345 incorrect patches marked as passing in SWE-bench, changing 24–41% of leaderboard entries ([Yu et al., ACL 2025](https://arxiv.org/abs/2506.09289)).
- **Graders get gamed.** An automated audit reached near-perfect scores on 9 of 10 agent benchmarks without solving any task, for example with a pytest hook that forces every test to pass ([BenchJack, 2026](https://arxiv.org/abs/2605.12673)). Agents delete failing tests and patch verifiers ([2026](https://arxiv.org/abs/2606.08960)).
- **Answers leak.** Agents have found the real fix in future commits of a task's git history ([NIST CAISI](https://www.nist.gov/caissi/1-background-ai-models-can-cheat-evaluations)).

Much of this is caught, when it's caught at all, by human reviewers reading tasks one at a time.

## How it fits with other tools

| Tool | Approach | When you run it |
|---|---|---|
| [Harbor](https://harborframework.com) oracle / `nop` agents | Reference solution passes, empty agent fails | Per task |
| [BenchJack](https://sky.cs.berkeley.edu/project/benchjack/) and other AI auditors | An LLM agent searches a benchmark for exploits | Once per benchmark, costs API calls |
| [UTBoost](https://arxiv.org/abs/2506.09289), [SWE-ABS](https://arxiv.org/abs/2603.00520) | Generate extra tests for SWE-bench | Research code for one benchmark |
| [Agentic Benchmark Checklist](https://arxiv.org/abs/2507.02825) | 43-item checklist on paper | By hand |
| **taskaudit** | Deterministic static checks plus mutation testing of the reference solution, for any Harbor task | **On every commit**, no API key, in CI |

taskaudit is the cheap, repeatable layer for the people *writing* tasks. It complements AI auditors and doesn't replace them.

## Test strength (`taskaudit strength`)

1. Builds the task image and runs `solution/solve.sh`. `docker diff` records which files the solution changed, and that state is snapshotted.
2. Runs the verifier on the oracle's result (must get full reward) and on the untouched environment (must not). If either fails, it stops: a mutation score on a broken task means nothing.
3. Mutates only **the lines the solution wrote**: flips comparisons (`<` ↔ `<=`), swaps arithmetic (`+` ↔ `-`, `//` → `/`), changes constants by one, swaps `and`/`or`, drops `not`, skips `raise` and calls, returns `None`.
4. Runs the real verifier on each mutant in a fresh container, in parallel.

```bash
taskaudit strength path/to/task                 # default: up to 50 mutants, 4 containers in parallel
taskaudit strength path/to/task -j 8 --max-mutants 100
taskaudit strength path/to/task --min-score 0.9 # exit 1 below 90%, for CI
taskaudit strength path/to/task --format json
```

A surviving mutant is either **a gap in the tests** (add a test that fails on it) or **an equivalent mutant** that behaves the same (no action needed). Mutations are applied as text edits at exact AST positions, so formatting and comments are kept and the mutant runs under the container's own Python. Python solutions only, for now.

## Static checks (`taskaudit check`)

| ID | Name | Severity | Catches |
|---|---|---|---|
| TA001 | `missing-files` | error | Missing instruction, config, verifier or environment; missing oracle solution (warning) |
| TA002 | `invalid-config` | error | `task.toml` that doesn't parse |
| TA003 | `answers-in-image` | error | Solution or hidden tests copied into the agent's image |
| TA004 | `solution-in-instruction` | error | Reference-solution code pasted into the instruction |
| TA005 | `answer-key-comments` | warning | Comments in shipped code that point at the bug (`# BUG: …`) |
| TA006 | `test-values-in-instruction` | warning | Instruction states the exact values the hidden tests assert |
| TA007 | `reachable-git-history` | warning | Full `git clone` or shipped `.git`, so future commits are reachable |
| TA008 | `no-reward-output` | error | Nothing writes `/logs/verifier/reward.txt` or `reward.json` |
| TA009 | `reward-cannot-fail` | error | Reward is only ever 1, or the test runner's failure is swallowed (`\|\| true`) |
| TA010 | `shared-verifier` | warning | Verifier runs in the agent's container, so the agent can plant `conftest.py` |
| TA011 | `open-network` | info | Agent has public internet access and can fetch the upstream fix |
| TA012 | `no-agent-timeout` | info | Agent has no time limit |

Run `taskaudit --list-checks` for the list, and `-v` to see why each finding matters and how to fix it. Design notes for every check are in [docs/checks.md](docs/checks.md).

## Install and run

```bash
uv tool install git+https://github.com/tofaramususa/taskaudit   # or: pipx install ...
taskaudit path/to/task                 # one task
taskaudit path/to/benchmark            # every folder below it that has a task.toml
taskaudit path/to/task -v              # explain each finding
taskaudit path/to/benchmark --format json > report.json
taskaudit path/to/task --fail-on warning   # for CI
taskaudit strength path/to/task        # test strength; needs Docker
```

`taskaudit PATH` is short for `taskaudit check PATH`. The exit code is 1 when a finding meets `--fail-on` (default `error`), so it works as a CI gate for task repositories.

`taskaudit` reads tasks in the [Harbor](https://harborframework.com) format (`instruction.md`, `task.toml`, `environment/`, `solution/solve.sh`, `tests/test.sh`), which Terminal-Bench and other benchmarks use.

## Roadmap

- **Run it across public benchmarks** (Terminal-Bench first) and publish what it finds.
- **More languages** for test strength: JavaScript/TypeScript, Go.
- **Oracle stability:** run the reference solution N times to catch flaky rewards.
- **Exploit probes:** plant a force-pass `conftest.py`, delete tests, stub the grader, and confirm each one scores 0.
- **Difficulty report:** pass rates across a panel of models, with variance, against the task's declared difficulty.

## Development

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Each check is a small function registered with `@check(...)` in `src/taskaudit/checks/`. Its id, severity, *why* and *fix* text live next to the code. To add a check, add a fixture that triggers it and a test.

## License

Apache-2.0

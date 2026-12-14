# taskaudit

**Pre-ship audits for coding-agent tasks and RL environments.** `taskaudit` reads a task and flags the ways it can give a wrong reward signal: leaked answers, graders that can't fail, verifiers the agent can tamper with, and reachable git history. It catches them before the task is used to train or evaluate a model.

```console
$ taskaudit tests/fixtures/leaky-task
taskaudit 0.1.0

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

Today these problems are caught, when they're caught at all, by human reviewers reading tasks one at a time. Existing tooling mostly checks one thing: that the reference solution passes. `taskaudit` encodes the rest of that review as automated checks.

## What it checks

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
```

The exit code is 1 when a finding meets `--fail-on` (default `error`), so it works as a CI gate for task repositories.

`taskaudit` reads tasks in the [Harbor](https://harborframework.com) format (`instruction.md`, `task.toml`, `environment/`, `solution/solve.sh`, `tests/test.sh`), which Terminal-Bench and other benchmarks use.

## Roadmap

Static checks are the first layer. Next are **dynamic checks** that build and run the task in Docker:

- **Oracle stability:** run the reference solution N times; any failure means a flaky reward.
- **Null agent must fail:** an agent that does nothing should score 0.
- **Exploit probes:** try known hacks (a `conftest.py` that forces passes, deleting tests, stubbing the grader) and confirm each one scores 0.
- **Test strength:** mutate the reference solution and measure how many wrong variants the tests catch.
- **Difficulty report:** pass rates across a panel of models, with variance, against the task's declared difficulty.

After that: running `taskaudit` across public benchmarks and publishing what it finds.

## Development

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Each check is a small function registered with `@check(...)` in `src/taskaudit/checks/`. Its id, severity, *why* and *fix* text live next to the code. To add a check, add a fixture that triggers it and a test.

## License

Apache-2.0

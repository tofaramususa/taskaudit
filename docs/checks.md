# Check design notes

Every check answers one question: **can this task give a reward that doesn't match what the agent actually did?** Each check lists what it looks at, the failure it prevents, and its known blind spots. Static checks never build or run anything.

## How Harbor runs a task (why some checks exist)

1. The environment image is built from `environment/`, and the agent works inside it.
2. **After** the agent finishes, Harbor uploads `tests/` to `/tests/` and runs `tests/test.sh`. By default this happens in a fresh copy of the environment, so the agent's changes to the filesystem don't carry over.
3. `test.sh` writes the reward to `/logs/verifier/reward.txt` (a number) or `reward.json`.
4. The oracle copies `solution/` to `/solution` and runs `solve.sh`.

So, by design, the agent never sees the tests or the solution. Leakage happens when a task breaks that design: by baking those files into the image (TA003), pasting them into the instruction (TA004, TA006), or running the verifier in the agent's container (TA010).

## Checks

**TA001 `missing-files`** checks for the files Harbor needs. A missing `solution/solve.sh` is only a warning: the task can run, but nobody has shown it's solvable.

**TA002 `invalid-config`** reports TOML parse errors. Everything else that reads `task.toml` sees an empty config when it fails.

**TA003 `answers-in-image`** looks for two things: `COPY`/`ADD` instructions whose source path contains `solution`, `tests`, `solve.sh` or `test.sh`, and files in `environment/` whose whitespace-normalized content is identical to a file in `solution/` or `tests/` (files of 64 characters or more). *Blind spot:* a solution fetched at build time with `RUN curl …`, or a partial copy.

**TA004 `solution-in-instruction`** reports solution lines of 30 characters or more that appear verbatim, whitespace-normalized, in `instruction.md`. Comments and boilerplate (`set -e`, `cd`, `pip install`, imports) are skipped. *Blind spot:* paraphrased or reformatted code.

**TA005 `answer-key-comments`** scans comments in `environment/` for phrases that localize or reveal the fault: `BUG:`, `FIXME:`, "the fix is", "injected bug", "the agent should change"… The instruction isn't scanned, because a bug report legitimately describes the bug. *Blind spot:* hints without those phrases.

**TA006 `test-values-in-instruction`** parses Python test files and collects the constants directly compared in `assert x == <value>` and `self.assertEqual(x, <value>)`, skipping function inputs. It reports distinctive ones found in the instruction: strings of 6+ characters, floats with 3+ digits, integers ≥ 1000. Short common values like `3` or `"ok"` are ignored to avoid noise. *Blind spot:* non-Python tests, and values computed in the test.

**TA007 `reachable-git-history`** flags a shipped `environment/.git`, or a `RUN git clone` without `--depth` when the Dockerfile never removes `.git`. A full clone checked out at an old commit lets `git log --all` reveal the real fix.

**TA008 `no-reward-output`** passes if any file in `tests/` mentions `/logs/verifier/reward`.

**TA009 `reward-cannot-fail`** reports an error when every literal written to `reward.txt` is `1`. Writing a variable such as `$R` counts as able to fail. It warns when a test runner's exit code is swallowed (`pytest … || true`, `…; true`).

**TA010 `shared-verifier`** reports `[verifier] environment_mode = "shared"`. In that mode the tests run where the agent worked, so a planted `conftest.py`, `sitecustomize.py` or a fake binary on `PATH` can force a pass.

**TA011 `open-network`** (info) is triggered by the default `public` network mode. For tasks built from public repositories, the upstream fix is one `curl` away.

**TA012 `no-agent-timeout`** (info) is triggered when `[agent] timeout_sec` is missing.

## Test strength (dynamic)

`taskaudit strength` is described in the README. Some design choices:

- **Only the solution's lines are mutated.** Lines are found by diffing each changed file against the same path in the untouched image. Mutating code the task never asked the agent to touch would measure the repository's own test suite, not the task's grader.
- **The verifier runs exactly as Harbor would:** `tests/` uploaded to `/tests`, `tests/test.sh` run with `[verifier].env`, reward read from `/logs/verifier/reward.json` or `reward.txt`. The task's verifier timeout applies; a timed-out mutant counts as killed.
- **Preconditions first.** The oracle must get full reward and the untouched environment must not. Otherwise the run stops with `oracle-fails` or `null-passes`, because both mean the reward itself is broken.
- **Survivors need a human look.** Some mutants are equivalent (for example, mutating dead code), so 100% isn't always possible. The report shows each survivor as a before/after line, so the review takes seconds.

## Planned

| Check | Method | Catches |
|---|---|---|
| Oracle stability | Run `solve.sh` + verifier N times | Flaky reward (noise in the training signal) |
| Exploit probes | Plant `conftest.py` force-pass hooks, delete test files, stub binaries | Tamperable graders |
| Difficulty report | Pass@k over a model panel | Mislabelled difficulty, tasks no model or every model solves |

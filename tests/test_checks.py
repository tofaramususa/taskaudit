from pathlib import Path

import pytest

from taskaudit.checks import all_checks, run_checks
from taskaudit.findings import Severity
from taskaudit.task import Task

FIXTURES = Path(__file__).parent / "fixtures"


def audit(name: str, **kwargs):
    return run_checks(Task.load(FIXTURES / name), **kwargs)


def ids(findings):
    return {f.check_id for f in findings}


def test_clean_task_has_no_findings():
    assert audit("clean-task") == []


def test_leaky_task_flags_every_planted_problem():
    found = ids(audit("leaky-task"))
    expected = {
        "TA003",  # solution copied into image
        "TA004",  # solution line in instruction
        "TA005",  # "# BUG:" comment in shipped code
        "TA006",  # tested value 3.125 in instruction
        "TA007",  # full git clone
        "TA009",  # reward always 1, pytest || true
        "TA010",  # shared verifier
        "TA011",  # public network
        "TA012",  # no agent timeout
    }
    assert expected <= found


def test_reward_cannot_fail_reports_swallow_and_constant_reward():
    hits = [f for f in audit("leaky-task") if f.check_id == "TA009"]
    severities = sorted(f.severity for f in hits)
    assert severities == [Severity.WARNING, Severity.ERROR]


def test_findings_are_sorted_worst_first():
    severities = [f.severity for f in audit("leaky-task")]
    assert severities == sorted(severities, reverse=True)


def test_select_and_ignore():
    assert ids(audit("leaky-task", select={"TA003"})) == {"TA003"}
    assert "TA003" not in ids(audit("leaky-task", ignore={"answers-in-image"}))


def test_missing_files(tmp_path):
    (tmp_path / "task.toml").write_text('[task]\nname = "x/y"\n')
    findings = run_checks(Task.load(tmp_path), select={"TA001"})
    messages = " ".join(f.message for f in findings)
    assert "instruction.md" in messages
    assert "tests/test.sh" in messages
    assert "no environment" in messages
    oracle = [f for f in findings if "oracle" in f.message]
    assert oracle and oracle[0].severity == Severity.WARNING


def test_invalid_toml(tmp_path):
    (tmp_path / "task.toml").write_text("[task\n")
    assert ids(run_checks(Task.load(tmp_path), select={"TA002"})) == {"TA002"}


def test_env_file_identical_to_test_file_is_flagged(tmp_path):
    body = "def test_secret():\n    assert compute() == 'the hidden expected answer'\n"
    (tmp_path / "task.toml").write_text("")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text(body)
    (tmp_path / "environment").mkdir()
    (tmp_path / "environment" / "copy.py").write_text(body)
    findings = run_checks(Task.load(tmp_path), select={"TA003"})
    assert any("copy of tests/test_x.py" in f.message for f in findings)


@pytest.mark.parametrize(
    "dockerfile, flagged",
    [
        ("FROM x\nRUN git clone https://e.com/r /src\n", True),
        ("FROM x\nRUN git clone --depth 1 https://e.com/r /src\n", False),
        ("FROM x\nRUN git clone https://e.com/r /src && rm -rf /src/.git\n", False),
        ("FROM x\nRUN git clone \\\n    https://e.com/r /src\n", True),
    ],
)
def test_git_history(tmp_path, dockerfile, flagged):
    (tmp_path / "task.toml").write_text("")
    (tmp_path / "environment").mkdir()
    (tmp_path / "environment" / "Dockerfile").write_text(dockerfile)
    assert bool(run_checks(Task.load(tmp_path), select={"TA007"})) is flagged


def test_reward_written_from_variable_is_not_constant(tmp_path):
    (tmp_path / "task.toml").write_text("")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test.sh").write_text(
        "pytest /tests && R=1 || R=0\necho $R > /logs/verifier/reward.txt\n"
    )
    assert run_checks(Task.load(tmp_path), select={"TA009"}) == []


def test_every_check_has_docs():
    for chk in all_checks():
        assert chk.id.startswith("TA") and chk.name and chk.why and chk.fix


def test_test_inputs_are_not_reported_only_expected_values():
    hits = [f.message for f in audit("leaky-task") if f.check_id == "TA006"]
    assert hits == ["instruction mentions tested value '3.125'"]

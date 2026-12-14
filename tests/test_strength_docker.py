"""End-to-end test-strength runs. They need Docker and take ~30 seconds each."""

from pathlib import Path

import pytest

from taskaudit.dynamic import docker
from taskaudit.dynamic.strength import measure
from taskaudit.task import Task

FIXTURES = Path(__file__).parent / "fixtures"

pytestmark = pytest.mark.skipif(not docker.available(), reason="docker not available")


def test_thorough_tests_kill_every_mutant():
    report = measure(Task.load(FIXTURES / "clean-task"), jobs=6)
    assert report.status == "ok", report.detail
    assert report.oracle_reward == 1.0 and report.null_reward == 0.0
    assert report.results and report.score == 1.0


def test_weak_tests_let_wrong_solutions_through():
    report = measure(Task.load(FIXTURES / "weak-tests-task"), jobs=6)
    assert report.status == "ok", report.detail
    survivors = {(r.mutant.line, r.mutant.operator) for r in report.survivors}
    assert (3, "skip `raise`") in survivors  # empty list never tested
    assert (7, "return `None`") in survivors  # odd-length list never tested
    assert report.score < 1.0

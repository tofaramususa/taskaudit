import json
from pathlib import Path

from taskaudit.cli import main

FIXTURES = Path(__file__).parent / "fixtures"


def test_clean_task_exits_zero(capsys):
    assert main([str(FIXTURES / "clean-task"), "--no-color"]) == 0
    assert "no problems found" in capsys.readouterr().out


def test_leaky_task_exits_one(capsys):
    assert main([str(FIXTURES / "leaky-task"), "--no-color"]) == 1
    assert "TA003 answers-in-image" in capsys.readouterr().out


def test_fail_on_info_fails_leaky_but_not_clean():
    assert main([str(FIXTURES / "clean-task"), "--fail-on", "info"]) == 0
    assert main([str(FIXTURES / "leaky-task"), "--fail-on", "info"]) == 1


def test_folder_of_tasks_and_json(capsys):
    assert main([str(FIXTURES), "--format", "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    names = [t["name"] for t in data["tasks"]]
    assert names == [
        "examples/median-even-length",
        "examples/leaky-median",
        "examples/median-weak-tests",
    ]
    assert data["tasks"][1]["counts"]["error"] >= 3
    assert data["tasks"][2]["counts"]["error"] == 0


def test_list_checks(capsys):
    assert main(["--list-checks"]) == 0
    assert "TA001" in capsys.readouterr().out

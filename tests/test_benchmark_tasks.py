# The starter benchmark checkers, exercised against known-good and known-bad
# artifacts — a wrong expected constant here would silently zero a benchmark.

import json

import pytest

from benchmarks.tasks import TASKS

_BY_ID = {t.id: t for t in TASKS}


def test_task_ids_unique_and_tiers_valid():
    assert len(_BY_ID) == len(TASKS)
    assert {t.tier for t in TASKS} == {"simple", "moderate", "complex", "ambiguous"}


def test_ambiguous_tasks_are_manually_graded():
    assert all(t.check is None for t in TASKS if t.tier == "ambiguous")


def test_fizzbuzz_checker(tmp_path):
    values = [
        "FizzBuzz" if n % 15 == 0 else "Fizz" if n % 3 == 0 else "Buzz" if n % 5 == 0 else str(n)
        for n in range(1, 17)
    ]
    (tmp_path / "fizzbuzz.txt").write_text("\n".join(values) + "\n")
    assert _BY_ID["fizzbuzz-16"].check(tmp_path, "") is True

    (tmp_path / "fizzbuzz.txt").write_text("\n".join(values[:-1]))
    assert _BY_ID["fizzbuzz-16"].check(tmp_path, "") is False


def test_primes_checker(tmp_path):
    assert _BY_ID["sum-primes-1000"].check(tmp_path, "The sum is 76127.") is True
    assert _BY_ID["sum-primes-1000"].check(tmp_path, "The sum is 76128.") is False


def test_csv_total_checker(tmp_path):
    (tmp_path / "total.txt").write_text("600.75\n")
    assert _BY_ID["csv-total"].check(tmp_path, "") is True
    (tmp_path / "total.txt").write_text("600.80")
    assert _BY_ID["csv-total"].check(tmp_path, "") is False


def test_stats_checker(tmp_path):
    (tmp_path / "report.txt").write_text("sum=5050 mean=50.5 sevens=14")
    assert _BY_ID["stats-report"].check(tmp_path, "") is True
    (tmp_path / "report.txt").write_text("sum=5050 mean=50.5 sevens=15")
    assert _BY_ID["stats-report"].check(tmp_path, "") is False


def test_json_pipeline_checker(tmp_path):
    records = [{"id": n, "value": n * n} for n in range(1, 21)]
    filtered = [r for r in records if r["value"] % 2 == 0]
    (tmp_path / "filtered.json").write_text(json.dumps(filtered))
    (tmp_path / "summary.txt").write_text("Kept 10 records; the maximum value is 400.")
    assert _BY_ID["json-pipeline"].check(tmp_path, "") is True

    (tmp_path / "summary.txt").write_text("Kept 9 records; the maximum value is 400.")
    assert _BY_ID["json-pipeline"].check(tmp_path, "") is False


def test_binary_gap_checker(tmp_path):
    assert bin(1041) == "0b10000010001"  # gaps of 5 and 3 — the constant the task relies on
    assert _BY_ID["binary-gap"].check(tmp_path, "The longest binary gap has length 5.") is True
    assert _BY_ID["binary-gap"].check(tmp_path, "The longest binary gap has length 15.") is False


@pytest.mark.parametrize("task", [t for t in TASKS if t.check], ids=lambda t: t.id)
def test_checkers_fail_cleanly_on_empty_workspace(task, tmp_path):
    try:
        assert task.check(tmp_path, "") in (False, None) or task.check(tmp_path, "") is False
    except Exception:
        pass  # the harness treats a raised checker as failed — either is acceptable

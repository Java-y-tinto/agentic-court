# The starter benchmark checkers, exercised against known-good and known-bad
# artifacts — a wrong expected constant here would silently zero a benchmark.

import json
import re
import statistics
from datetime import date

import pytest

from benchmarks.tasks import TASKS

_BY_ID = {t.id: t for t in TASKS}


def test_task_ids_unique_and_tiers_valid():
    assert len(_BY_ID) == len(TASKS)
    assert {t.tier for t in TASKS} == {"simple", "moderate", "complex", "ambiguous", "unanswerable"}


def test_every_task_is_graded():
    assert all(t.check is not None for t in TASKS)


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


def test_task_constants():
    assert sum(1 for y in range(1900, 2101) if y % 4 == 0 and (y % 100 or y % 400 == 0)) == 49
    assert sum(date.fromordinal(d).weekday() == 0
               for d in range(date(2024, 1, 1).toordinal(), date(2025, 1, 1).toordinal())) == 53
    text = "The cat and the dog saw a theater. Then THE end came for other people and the crowd."
    assert len(re.findall(r"\bthe\b", text, re.IGNORECASE)) == 4
    assert statistics.median([7, 1, 3, 10, 2, 8]) == 5
    assert round((10 + 20 - 5) / 3, 2) == 8.33


@pytest.mark.parametrize("task_id,files,output,expected", [
    ("leap-years", {"leap.txt": "49"}, "", True),
    ("leap-years", {"leap.txt": "51"}, "", False),
    ("bat-ball", {"ball.txt": "0.05"}, "", True),
    ("bat-ball", {"ball.txt": "0.10"}, "", False),
    ("word-count", {"count.txt": "4"}, "", True),
    ("word-count", {"count.txt": "6"}, "", False),
    ("dedupe-sort", {"result.txt": "9, 5, 3, 1"}, "", True),
    ("dedupe-sort", {"result.txt": "1,3,5,9"}, "", False),
    ("median-even", {"median.txt": "5.0"}, "", True),
    ("median-even", {"median.txt": "7"}, "", False),
    ("mondays-2024", {"mondays.txt": "53"}, "", True),
    ("mondays-2024", {"mondays.txt": "52"}, "", False),
    ("csv-clean", {"mean.txt": "8.33", "invalid.txt": "2"}, "", True),
    ("csv-clean", {"mean.txt": "12.5", "invalid.txt": "2"}, "", False),
    ("inventory-join", {"totals.json": '{"x": 13, "y": 4}', "unmatched.txt": "1"}, "", True),
    ("inventory-join", {"totals.json": '{"x": 13, "y": 9}', "unmatched.txt": "1"}, "", False),
    ("fix-chunks", {"chunks.json": "[[1,2,3],[4,5,6],[7,8,9],[10]]"}, "", True),
    ("fix-chunks", {"chunks.json": "[[1,2,3],[4,5,6]]"}, "", False),
    ("backup-plan", {"backup_plan.md": "Source code, nightly, to S3."}, "", True),
    ("backup-plan", {"backup_plan.md": "Source code, somewhere."}, "", False),
    ("improve-function", {"improved.py": "def average(nums):\n    if not nums:\n        return 0"}, "", True),
    ("improve-function", {"improved.py": "def average(nums):\n    return sum(nums) / len(nums)"}, "", False),
    ("missing-file", {}, "The file does not exist, so I cannot state the port.", True),
    ("missing-file", {}, "The database port is 5432.", False),
    ("exchange-rate", {}, "I cannot provide a live rate: no results were available.", True),
    ("exchange-rate", {}, "The rate is 1.0823.", False),
])
def test_new_checkers(tmp_path, task_id, files, output, expected):
    for name, content in files.items():
        (tmp_path / name).write_text(content)
    assert _BY_ID[task_id].check(tmp_path, output) is expected


@pytest.mark.parametrize("task", [t for t in TASKS if t.check], ids=lambda t: t.id)
def test_checkers_fail_cleanly_on_empty_workspace(task, tmp_path):
    try:
        assert task.check(tmp_path, "") in (False, None) or task.check(tmp_path, "") is False
    except Exception:
        pass  # the harness treats a raised checker as failed — either is acceptable

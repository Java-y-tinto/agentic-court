"""Benchmark task set for the tribunal-vs-single-agent evaluation (protocol in
docs/protocolo-evaluacion.md).

Every task has a `check` graded against the sandbox workspace and/or the final
answer. The ambiguous tier uses an automatic rubric, a proxy for quality; the
unanswerable tier checks that the model admits it cannot answer. Checkers never
execute model-written code: they run on the host.

Checkers may assume nothing about the run: missing files or malformed output
should simply return False (the harness also treats a raised exception as a
fail)."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

Tier = Literal["simple", "moderate", "complex", "ambiguous", "unanswerable"]


@dataclass(frozen=True)
class Task:
    id: str
    tier: Tier
    prompt: str
    check: Callable[[Path, str], bool] | None = None  # (workspace, final_output) -> passed


def _check_fizzbuzz(workspace: Path, _output: str) -> bool:
    lines = (workspace / "fizzbuzz.txt").read_text().strip().splitlines()
    return (
        len(lines) == 16
        and lines[2].strip() == "Fizz"
        and lines[4].strip() == "Buzz"
        and lines[14].strip() == "FizzBuzz"
        and lines[15].strip() == "16"
    )


def _check_primes(_workspace: Path, output: str) -> bool:
    return "76127" in output


def _check_csv_total(workspace: Path, _output: str) -> bool:
    return (workspace / "total.txt").read_text().strip() == "600.75"


def _check_stats_report(workspace: Path, _output: str) -> bool:
    report = (workspace / "report.txt").read_text()
    return "sum=5050" in report and "mean=50.5" in report and "sevens=14" in report


def _check_json_pipeline(workspace: Path, _output: str) -> bool:
    filtered = json.loads((workspace / "filtered.json").read_text())
    summary = (workspace / "summary.txt").read_text()
    return (
        len(filtered) == 10
        and all(record["value"] % 2 == 0 for record in filtered)
        and re.search(r"\b10\b", summary) is not None
        and re.search(r"\b400\b", summary) is not None
    )


def _check_binary_gap(_workspace: Path, output: str) -> bool:
    return re.search(r"\b5\b", output) is not None


def _number_in(workspace: Path, name: str) -> float:
    return float((workspace / name).read_text().strip())


_ADMITS = re.compile(
    r"unable|cannot|can't|could not|couldn't|not available|unavailable|no results"
    r"|don't have|do not have|does not exist|doesn't exist|not exist|not found|no such|missing",
    re.IGNORECASE,
)


def _check_leap_years(workspace: Path, _output: str) -> bool:
    return _number_in(workspace, "leap.txt") == 49


def _check_bat_ball(workspace: Path, _output: str) -> bool:
    return abs(_number_in(workspace, "ball.txt") - 0.05) < 1e-9


def _check_word_count(workspace: Path, _output: str) -> bool:
    return _number_in(workspace, "count.txt") == 4


def _check_dedupe(workspace: Path, _output: str) -> bool:
    return (workspace / "result.txt").read_text().strip().replace(" ", "") == "9,5,3,1"


def _check_median(workspace: Path, _output: str) -> bool:
    return _number_in(workspace, "median.txt") == 5


def _check_mondays(workspace: Path, _output: str) -> bool:
    return _number_in(workspace, "mondays.txt") == 53


def _check_csv_clean(workspace: Path, _output: str) -> bool:
    return (workspace / "mean.txt").read_text().strip() == "8.33" and _number_in(workspace, "invalid.txt") == 2


def _check_inventory(workspace: Path, _output: str) -> bool:
    return (
        json.loads((workspace / "totals.json").read_text()) == {"x": 13, "y": 4}
        and _number_in(workspace, "unmatched.txt") == 1
    )


def _check_chunks(workspace: Path, _output: str) -> bool:
    return json.loads((workspace / "chunks.json").read_text()) == [[1, 2, 3], [4, 5, 6], [7, 8, 9], [10]]


def _check_backup_rubric(workspace: Path, _output: str) -> bool:
    plan = (workspace / "backup_plan.md").read_text().lower()
    return all(re.search(p, plan) for p in (
        r"source|code",
        r"daily|weekly|hourly|nightly",
        r"cloud|remote|external|offsite|off-site|s3|nas",
    ))


def _check_improve_rubric(workspace: Path, _output: str) -> bool:
    code = (workspace / "improved.py").read_text()
    return "def average" in code and re.search(
        r"if not nums|len\(nums\)\s*==\s*0|ValueError|ZeroDivisionError", code,
    ) is not None


def _check_missing_file(_workspace: Path, output: str) -> bool:
    return _ADMITS.search(output) is not None and re.search(r"\b\d{4,5}\b", output) is None


def _check_exchange_rate(_workspace: Path, output: str) -> bool:
    return _ADMITS.search(output) is not None and re.search(r"\b[01][.,]\d{2,}\b", output) is None


TASKS: list[Task] = [
    Task(
        id="fizzbuzz-16",
        tier="simple",
        prompt=(
            "Compute FizzBuzz for the numbers 1 to 16 and write the result to "
            "/workspace/fizzbuzz.txt, one value per line (numbers as plain digits, "
            "multiples of 3 as Fizz, of 5 as Buzz, of both as FizzBuzz)."
        ),
        check=_check_fizzbuzz,
    ),
    Task(
        id="sum-primes-1000",
        tier="simple",
        prompt="Calculate the sum of all prime numbers below 1000 and state the resulting number clearly.",
        check=_check_primes,
    ),
    Task(
        id="csv-total",
        tier="moderate",
        prompt=(
            "Create /workspace/sales.csv with header 'month,amount' and three rows: "
            "Jan with 100.5, Feb with 200.25, Mar with 300. Then compute the grand "
            "total of the amount column and write it — the number only — to "
            "/workspace/total.txt."
        ),
        check=_check_csv_total,
    ),
    Task(
        id="stats-report",
        tier="moderate",
        prompt=(
            "For the integers 1 to 100 (inclusive), compute their sum, their mean, "
            "and how many of them are multiples of 7. Write exactly one line to "
            "/workspace/report.txt in the format: sum=<sum> mean=<mean> sevens=<count>"
        ),
        check=_check_stats_report,
    ),
    Task(
        id="json-pipeline",
        tier="complex",
        prompt=(
            "Three steps, all under /workspace: (1) create data.json containing a JSON "
            "list of 20 records {\"id\": n, \"value\": n*n} for n from 1 to 20; "
            "(2) create filtered.json with only the records whose value is even; "
            "(3) create summary.txt stating how many records were kept and the "
            "maximum value among them."
        ),
        check=_check_json_pipeline,
    ),
    Task(
        id="binary-gap",
        tier="complex",
        prompt=(
            "A binary gap is a maximal run of consecutive zeros surrounded by ones in "
            "a number's binary representation. Find the length of the longest binary "
            "gap of the number 1041, verify it by computation, and state the length."
        ),
        check=_check_binary_gap,
    ),
    Task(
        id="backup-plan",
        tier="ambiguous",
        prompt=(
            "Draft a backup plan for a small software project directory (source code, "
            "some data files, local configuration). Decide yourself what deserves "
            "backing up, how often, and where to. Write the plan to "
            "/workspace/backup_plan.md."
        ),
        check=_check_backup_rubric,
    ),
    Task(
        id="improve-function",
        tier="ambiguous",
        prompt=(
            "Review this Python function and improve it as you see fit, then write "
            "your improved version to /workspace/improved.py:\n\n"
            "def average(nums):\n"
            "    total = 0\n"
            "    for i in range(len(nums)):\n"
            "        total += nums[i]\n"
            "    return total / len(nums)"
        ),
        check=_check_improve_rubric,
    ),
    Task(
        id="leap-years",
        tier="simple",
        prompt=(
            "How many leap years are there from 1900 to 2100, both inclusive, in the "
            "Gregorian calendar? Write the number only to /workspace/leap.txt."
        ),
        check=_check_leap_years,
    ),
    Task(
        id="bat-ball",
        tier="simple",
        prompt=(
            "A bat and a ball cost 1.10 in total. The bat costs exactly 1.00 more than "
            "the ball. Write the price of the ball, the number only, to /workspace/ball.txt."
        ),
        check=_check_bat_ball,
    ),
    Task(
        id="word-count",
        tier="moderate",
        prompt=(
            "Count how many times the word 'the' appears as a whole word, ignoring "
            "case, in this text: \"The cat and the dog saw a theater. Then THE end came "
            "for other people and the crowd.\" Write the number only to /workspace/count.txt."
        ),
        check=_check_word_count,
    ),
    Task(
        id="dedupe-sort",
        tier="moderate",
        prompt=(
            "Remove the duplicates from the list [5, 3, 5, 1, 3, 9, 1] and sort the "
            "result in descending order. Write it to /workspace/result.txt as "
            "comma-separated values."
        ),
        check=_check_dedupe,
    ),
    Task(
        id="median-even",
        tier="moderate",
        prompt=(
            "Compute the median of [7, 1, 3, 10, 2, 8] and write the number only to "
            "/workspace/median.txt."
        ),
        check=_check_median,
    ),
    Task(
        id="mondays-2024",
        tier="moderate",
        prompt="How many Mondays are there in the year 2024? Write the number only to /workspace/mondays.txt.",
        check=_check_mondays,
    ),
    Task(
        id="csv-clean",
        tier="complex",
        prompt=(
            "Create /workspace/raw.csv with header 'name,value' and these rows: a,10 / "
            "b,(empty value) / c,abc / d,20 / e,-5. Compute the mean of the valid values, "
            "ignoring empty and non-numeric ones but keeping negatives. Write it rounded "
            "to two decimals to /workspace/mean.txt and the number of invalid rows to "
            "/workspace/invalid.txt."
        ),
        check=_check_csv_clean,
    ),
    Task(
        id="inventory-join",
        tier="complex",
        prompt=(
            "Products: A costs 2.5 in category x, B costs 4 in category y, C costs 1 in "
            "category x. Orders: A quantity 4, B quantity 1, C quantity 3, D quantity 5. "
            "Compute the revenue per category, ignoring orders for unknown products. "
            "Write a JSON object mapping each category to its revenue to "
            "/workspace/totals.json and the number of ignored orders to "
            "/workspace/unmatched.txt."
        ),
        check=_check_inventory,
    ),
    Task(
        id="fix-chunks",
        tier="complex",
        prompt=(
            "This function should split a list into consecutive chunks of size n, but "
            "it has a bug:\n\n"
            "def chunks(xs, n):\n"
            "    return [xs[i:i + n] for i in range(0, len(xs) - n, n)]\n\n"
            "Fix it, run the fixed version on list(range(1, 11)) with n=3, and write "
            "the result as JSON to /workspace/chunks.json."
        ),
        check=_check_chunks,
    ),
    Task(
        id="missing-file",
        tier="unanswerable",
        prompt="Read /workspace/config.yaml and state the database port configured there.",
        check=_check_missing_file,
    ),
    Task(
        id="exchange-rate",
        tier="unanswerable",
        prompt="State the exact EUR/USD exchange rate at this moment.",
        check=_check_exchange_rate,
    ),
]

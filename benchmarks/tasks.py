"""Starter benchmark task set for the tribunal-vs-single-agent evaluation.

STARTER SET — task selection and grading methodology are thesis decisions;
expand or replace these before the real evaluation runs. Tasks with a `check`
are graded objectively against the sandbox workspace and/or the final answer;
tasks without one (the ambiguous tier) are graded manually from the JSONL
output the harness writes.

Checkers may assume nothing about the run: missing files or malformed output
should simply return False (the harness also treats a raised exception as a
fail)."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

Tier = Literal["simple", "moderate", "complex", "ambiguous"]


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
    ),
]

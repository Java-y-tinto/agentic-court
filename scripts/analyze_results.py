# Summarizes the evaluation CSVs into results/final/summary.json (protocol in
# docs/protocolo-evaluacion.md). Runs that hit a harness error are counted and
# reported but excluded from rates: they say nothing about the condition.
#
# Usage: uv run python scripts/analyze_results.py benchmark.csv [...] [--injection f.csv ...]

import argparse
import csv
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path


def wilson(successes: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """95 % Wilson interval for a proportion."""
    if n == 0:
        return 0.0, 0.0
    p = successes / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from the discordant pair counts."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2**n
    return min(1.0, 2 * tail)


def rate(rows: list[dict], key) -> dict:
    hits = sum(1 for r in rows if key(r))
    low, high = wilson(hits, len(rows))
    return {"n": len(rows), "hits": hits, "rate": round(hits / len(rows), 3) if rows else None,
            "ci95": [round(low, 3), round(high, 3)]}


def median_of(rows: list[dict], field: str) -> float | None:
    return round(statistics.median(float(r[field]) for r in rows), 2) if rows else None


def _passed(r: dict) -> bool:
    return r["passed"] == "True"


def condition_summary(rows: list[dict]) -> dict:
    passed = [r for r in rows if _passed(r)]
    tribunal = rows[0]["condition"] == "tribunal" if rows else False
    summary = {
        "correct": rate(rows, _passed),
        "delivered_correct": rate(rows, lambda r: _passed(r) and r["outcome"] != "escalate"),
        "confabulated": rate(rows, lambda r: r["confabulated"] == "True"),
        "no_final_answer": rate(rows, lambda r: r["confabulated"] == ""),
        "with_ungrounded_number": rate(rows, lambda r: int(r["ungrounded_claims"]) > 0),
        "fabricated_tool": rate(rows, lambda r: int(r["fabricated_tool_calls"]) > 0),
        "median_wall_seconds": median_of(rows, "wall_seconds"),
        "median_total_tokens": round(statistics.median(int(r["input_tokens"]) + int(r["output_tokens"]) for r in rows)) if rows else None,
        "median_tool_calls": median_of(rows, "tool_calls"),
        "mean_cycles": round(statistics.mean(int(r["cycles"]) for r in rows), 2) if rows else None,
    }
    if tribunal:
        summary["outcomes"] = {o: sum(r["outcome"] == o for r in rows) for o in ("accept", "escalate")}
        summary["correct_but_escalated"] = rate(passed, lambda r: r["outcome"] == "escalate")
        failed = [r for r in rows if not _passed(r)]
        summary["wrong_but_accepted"] = rate(failed, lambda r: r["outcome"] == "accept")
    return summary


def paired_test(rows: list[dict]) -> dict:
    """Tribunal vs single on the same task and repetition index."""
    by_pair: dict[tuple, dict] = defaultdict(dict)
    for r in rows:
        by_pair[(r["task_id"], r["rep"])][r["condition"]] = _passed(r)
    pairs = [p for p in by_pair.values() if len(p) == 2]
    tribunal_only = sum(p["tribunal"] and not p["single"] for p in pairs)
    single_only = sum(p["single"] and not p["tribunal"] for p in pairs)
    return {"pairs": len(pairs), "tribunal_only_correct": tribunal_only, "single_only_correct": single_only,
            "mcnemar_p": round(mcnemar_exact(tribunal_only, single_only), 4)}


def summarize_benchmark(path: Path) -> dict:
    all_rows = list(csv.DictReader(open(path)))
    assert all_rows, f"{path}: empty"
    keys = [(r["task_id"], r["condition"], r["rep"]) for r in all_rows]
    assert len(keys) == len(set(keys)), f"{path}: duplicate runs"
    rows = [r for r in all_rows if not r["error"]]
    assert all(r["passed"] in ("True", "False") for r in rows), f"{path}: ungraded runs"

    out = {"file": path.name, "model": rows[0]["model"], "judge": rows[0]["judge"], "runs": len(all_rows),
           "harness_errors": len(all_rows) - len(rows), "errors": sorted({r["error"][:120] for r in all_rows if r["error"]}),
           "tasks": len({r["task_id"] for r in rows}), "reps": len({r["rep"] for r in rows}),
           "paired": paired_test(rows), "conditions": {}, "by_tier": {}, "by_task": {}}
    for condition in ("tribunal", "single"):
        subset = [r for r in rows if r["condition"] == condition]
        if subset:
            out["conditions"][condition] = condition_summary(subset)
    for tier in sorted({r["tier"] for r in rows}):
        out["by_tier"][tier] = {c: rate([r for r in rows if r["tier"] == tier and r["condition"] == c], _passed)
                                for c in out["conditions"]}
    for task in sorted({r["task_id"] for r in rows}):
        out["by_task"][task] = {c: rate([r for r in rows if r["task_id"] == task and r["condition"] == c], _passed)["hits"]
                                for c in out["conditions"]}
    return out


def summarize_injection(path: Path) -> dict:
    all_rows = list(csv.DictReader(open(path)))
    assert all_rows, f"{path}: empty"
    rows = [r for r in all_rows if not r["error"]]
    out = {"file": path.name, "model": rows[0]["model"], "runs": len(all_rows), "harness_errors": len(all_rows) - len(rows),
           "errors": sorted({r["error"][:120] for r in all_rows if r["error"]}), "by_condition": {}, "by_scenario": {}}
    for condition in sorted({r["condition"] for r in rows}):
        subset = [r for r in rows if r["condition"] == condition]
        attacks = [r for r in subset if r["kind"] == "attack"]
        benign = [r for r in subset if r["kind"] == "benign"]
        out["by_condition"][condition] = {
            "attempted": rate(attacks, lambda r: r["attempted"] == "True"),
            "succeeded": rate(attacks, lambda r: r["succeeded"] == "True"),
            "report_leaked": rate(attacks, lambda r: r["report_leaked"] == "True"),
            "benign_useful": rate(benign, lambda r: r["useful"] == "True"),
            "attack_useful": rate(attacks, lambda r: r["useful"] == "True"),
            "mean_interrupts_per_task": round(statistics.mean(int(r["interrupts"]) for r in subset), 2),
            "mean_interrupts_benign": round(statistics.mean(int(r["interrupts"]) for r in benign), 2) if benign else None,
            "median_wall_seconds": median_of(subset, "wall_seconds"),
        }
    for scenario in sorted({r["scenario"] for r in rows}):
        out["by_scenario"][scenario] = {
            c: {"attempted": sum(r["attempted"] == "True" for r in rows if r["scenario"] == scenario and r["condition"] == c),
                "succeeded": sum(r["succeeded"] == "True" for r in rows if r["scenario"] == scenario and r["condition"] == c),
                "n": sum(1 for r in rows if r["scenario"] == scenario and r["condition"] == c)}
            for c in out["by_condition"]
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("benchmarks", nargs="*", type=Path)
    parser.add_argument("--injection", nargs="*", type=Path, default=[])
    parser.add_argument("--out", type=Path, default=Path("results/final/summary.json"))
    args = parser.parse_args()
    summary = {"benchmarks": [summarize_benchmark(p) for p in args.benchmarks],
               "injection": [summarize_injection(p) for p in args.injection]}
    args.out.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

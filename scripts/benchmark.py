# Tribunal vs single-agent benchmark runner (phase 3).
#
# For every task × condition × rep: a fresh sandbox session, one headless graph
# run (sandbox tools are AUTO_ALLOW, so no human in the loop), metrics from
# src/modules/metrics.py, and objective grading where the task defines a
# checker. Results land in results/<timestamp>.csv (metrics, one row per run)
# and results/<timestamp>.jsonl (full outputs, for manual grading of the
# ambiguous tier). Hallucination signals per run (fabricated_tool_calls,
# ungrounded_claims, confabulated): see benchmarks/grading.py.
#
# Memory is OFF by default: recalls from earlier benchmark tasks would
# contaminate the tribunal-vs-single comparison. `--memory on` is the opt-in
# third condition and uses a fresh store under results/ so the run starts cold.
#
# Usage:
#   uv run python scripts/benchmark.py [--reps 3] [--conditions tribunal,single]
#       [--tasks id,id] [--model SPEC] [--judge SPEC] [--memory off|on]
# Model SPECs take parameters: "qwen2.5?temperature=0.2&num_ctx=8192".

import argparse
import csv
import json
import os
import shutil
import sys
import uuid
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph

from benchmarks.grading import confabulated, numeric_grounding
from benchmarks.tasks import TASKS, Task

_FIELDS = [
    "task_id", "tier", "condition", "rep", "model", "judge",
    "wall_seconds", "cycles", "verdicts", "final_verdict", "outcome",
    "llm_calls", "llm_seconds", "input_tokens", "output_tokens", "tokens_by_role",
    "tool_calls", "tool_breakdown", "denied", "fabricated_tool_calls",
    "memory_recalls", "memory_records",
    "numeric_claims", "ungrounded_claims", "confabulated",
    "passed", "error",
]


def _outcome(verdicts: list[str]) -> str:
    """How the tribunal run actually ended. A final judge verdict of "retry"
    means the iteration budget converted it to an escalation (_route_verdict);
    the single condition has no verdicts and no outcome."""
    if not verdicts:
        return ""
    return "accept" if verdicts[-1] == "accept" else "escalate"


class OfflineSearch:
    """Search double: no benchmark task needs the web, and results must not depend
    on what a live engine returns on the day of the run."""

    def search(self, query: str, **_kwargs) -> dict:
        return {"results": []}


def build_single_agent(checkpointer=None):
    """The baseline: same model, same tools, same governance and tool-round cap
    as the tribunal worker — but no inspector/judge loop. One worker cycle;
    where the tribunal would hand off to the inspector, this graph ends."""
    from src.tools.policy import default_governance
    from src.tribunal.agents import worker
    from src.tribunal.graph import after_worker
    from src.tribunal.state import TribunalState

    graph = StateGraph(TribunalState)
    graph.add_node("worker", worker)
    graph.add_node("governance", default_governance())
    graph.add_edge(START, "worker")
    graph.add_conditional_edges("worker", after_worker, {"governance": "governance", "inspector": END})
    graph.add_edge("governance", "worker")
    return graph.compile(checkpointer=checkpointer)


def _grade(task: Task, workspace: Path, output: str) -> bool | None:
    if task.check is None:
        return None
    try:
        return bool(task.check(workspace, output))
    except Exception:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Tribunal vs single-agent benchmark")
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--conditions", default="tribunal,single")
    parser.add_argument("--tasks", default="", help="comma-separated task ids (default: all)")
    parser.add_argument("--model", default="", help='model spec, e.g. "qwen2.5?temperature=0.2"')
    parser.add_argument("--judge", default="", help="judge model spec (default: --model)")
    parser.add_argument("--memory", choices=["off", "on"], default="off")
    args = parser.parse_args()

    load_dotenv()  # TAVILY_API_KEY etc., host-side only, same as main.py

    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    results_dir = _ROOT / "results"
    results_dir.mkdir(exist_ok=True)

    os.environ["MEMORY"] = args.memory
    if args.memory == "on":
        os.environ["MEMORY_DIR"] = str(results_dir / f"{stamp}-memory")  # cold store per run

    # Imported after the env is settled; get_memory reads it on first call.
    from src.modules.memory import reset_memory
    reset_memory()  # cold store per run: drop any store built for a prior MEMORY_DIR

    from src.agent.graph import tribunal_init
    from src.modules.metrics import track_run
    from src.modules.models import ModelSelection, redact_spec, use_models
    from src.modules.sandbox import Sandbox, cleanup_stale_sandboxes
    from src.modules.web_search import WebSearch
    from src.tribunal.graph import build as build_tribunal

    selection = ModelSelection.from_specs(args.model, args.judge)
    runtime = os.getenv("SANDBOX_RUNTIME", "runsc")

    wanted = {t.strip() for t in args.tasks.split(",") if t.strip()}
    tasks = [t for t in TASKS if not wanted or t.id in wanted]
    if not tasks:
        raise SystemExit(f"No tasks match {sorted(wanted)}; known: {[t.id for t in TASKS]}")
    graphs = {"tribunal": build_tribunal(checkpointer=None), "single": build_single_agent()}
    conditions = [c.strip() for c in args.conditions.split(",") if c.strip()]
    unknown = [c for c in conditions if c not in graphs]
    if unknown:
        raise SystemExit(f"Unknown condition(s) {unknown}; known: {sorted(graphs)}")

    cleanup_stale_sandboxes()

    csv_path = results_dir / f"{stamp}.csv"
    jsonl_path = results_dir / f"{stamp}.jsonl"
    total = len(tasks) * len(conditions) * args.reps
    done = 0
    print(f"{total} runs → {csv_path}  (model={redact_spec(selection.model)} judge={redact_spec(selection.judge)} memory={args.memory})")

    with open(csv_path, "w", newline="") as csv_file, open(jsonl_path, "w") as jsonl_file:
        writer = csv.DictWriter(csv_file, fieldnames=_FIELDS)
        writer.writeheader()

        with use_models(selection):
            for task in tasks:
                for condition in conditions:
                    for rep in range(args.reps):
                        labels = dict(task_id=task.id, tier=task.tier, condition=condition,
                                      rep=rep, model=redact_spec(selection.model), judge=redact_spec(selection.judge))
                        output, passed, error = "", None, ""
                        # What the model legitimately saw — numbers in the answer
                        # must come from here to count as grounded.
                        grounding_sources = [task.prompt]
                        session_id = f"bench-{uuid.uuid4().hex[:8]}"
                        with (
                            Sandbox(session_id, _ROOT / "workspace", runtime=runtime) as sandbox,
                            WebSearch(client=OfflineSearch()),
                            track_run(**labels) as metrics,
                        ):
                            try:
                                final = graphs[condition].invoke(tribunal_init(task.prompt))
                                output = str(final.get("worker_output", ""))
                                grounding_sources += [str(final.get("memory_context") or ""),
                                                      *(str(m.content) for m in final.get("messages", [])
                                                        if getattr(m, "type", None) == "tool")]
                                passed = _grade(task, sandbox.workspace, output)
                            except Exception as exc:  # a flaky run must not kill the batch
                                error = f"{type(exc).__name__}: {exc}"

                        shutil.rmtree(_ROOT / "workspace" / session_id, ignore_errors=True)
                        outcome = _outcome(metrics.verdicts)
                        claims, ungrounded = numeric_grounding(output, grounding_sources)
                        row = {**metrics.as_row(), "outcome": outcome,
                               "numeric_claims": claims, "ungrounded_claims": ungrounded,
                               "confabulated": confabulated(passed, outcome, output),
                               "passed": "" if passed is None else passed, "error": error}
                        writer.writerow(row)
                        csv_file.flush()
                        jsonl_file.write(json.dumps({**labels, "output": output, "error": error}) + "\n")
                        jsonl_file.flush()

                        done += 1
                        status = error or (f"passed={passed}" if passed is not None else "ungraded")
                        print(f"[{done}/{total}] {task.id} · {condition} · rep {rep}: "
                              f"{metrics.as_row()['final_verdict'] or 'done'} in "
                              f"{metrics.wall_seconds:.1f}s · {status}")

    print(f"\nMetrics: {csv_path}\nOutputs: {jsonl_path}")


if __name__ == "__main__":
    main()

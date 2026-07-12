# Telemetry: the collector aggregates what instrumented code emits inside
# track_run(), and every emit_* is a no-op when no collector is active.

from langchain_core.messages import AIMessage

import src.tribunal.agents as tagents
from src.classes import PolicyEngine, Rule, Tool, Verdict
from src.modules.governance import Governance
from src.modules.metrics import (
    emit_cycle,
    emit_memory,
    emit_tool_call,
    emit_verdict,
    timed_invoke,
    track_run,
)
from tests.test_memory_hooks import FakeLLM, FakeMemory


def test_collector_aggregates_and_flattens():
    with track_run(task_id="t1", condition="tribunal", rep=0) as metrics:
        emit_cycle()
        emit_cycle()
        emit_tool_call("run_python", "allowed")
        emit_tool_call("run_python", "allowed")
        emit_tool_call("run_shell", "denied")
        emit_verdict("retry")
        emit_verdict("accept")
        emit_memory(recalled=2)
        emit_memory(recorded=1)

    row = metrics.as_row()
    assert row["task_id"] == "t1" and row["condition"] == "tribunal" and row["rep"] == 0
    assert row["cycles"] == 2
    assert row["verdicts"] == "retry|accept"
    assert row["final_verdict"] == "accept"
    assert row["tool_calls"] == 3
    assert row["tool_breakdown"] == "run_python:2|run_shell:1"
    assert row["denied"] == 1
    assert row["memory_recalls"] == 2 and row["memory_records"] == 1
    assert row["wall_seconds"] >= 0


def test_emits_are_noops_without_a_collector():
    emit_cycle()
    emit_tool_call("run_python", "allowed")
    emit_verdict("accept")
    emit_memory(recalled=1)  # nothing to assert — just must not raise


def test_nothing_leaks_between_runs():
    with track_run(rep=0) as first:
        emit_cycle()
    with track_run(rep=1) as second:
        emit_verdict("accept")

    assert first.cycles == 1 and first.verdicts == []
    assert second.cycles == 0 and second.verdicts == ["accept"]


def test_timed_invoke_attributes_tokens_and_latency_per_role():
    usage = {"input_tokens": 100, "output_tokens": 25, "total_tokens": 125}
    llm = FakeLLM(AIMessage(content="answer", usage_metadata=usage))

    with track_run() as metrics:
        response = timed_invoke("worker", llm, [])
        timed_invoke("judge", FakeLLM("accept"), [])  # no usage_metadata

    assert response.content == "answer"
    assert metrics.llm_calls == 2
    assert metrics.input_tokens["worker"] == 100 and metrics.output_tokens["worker"] == 25
    assert metrics.input_tokens["judge"] == 0  # counted as a call, no tokens reported
    assert metrics.llm_seconds > 0

    row = metrics.as_row()
    assert row["llm_calls"] == 2
    assert row["input_tokens"] == 100 and row["output_tokens"] == 25
    assert row["tokens_by_role"] == "judge:0+0|worker:100+25"


def test_timed_invoke_is_a_plain_invoke_without_a_collector():
    response = timed_invoke("worker", FakeLLM("hi"), [])
    assert response.content == "hi"


# --- instrumented code paths ---------------------------------------------------

def test_governance_emits_tool_outcomes():
    engine = PolicyEngine([
        Tool("free", lambda **_: "ok", Verdict.AUTO_ALLOW),
        Tool("bad", lambda **_: "ok", Verdict.AUTO_ALLOW,
             rules=[Rule(lambda _: True, "blocked", Verdict.AUTO_DENY)]),
    ])
    node = Governance(lambda: engine)
    state = {"messages": [AIMessage(content="", tool_calls=[
        {"name": "free", "args": {}, "id": "c1"},
        {"name": "bad", "args": {}, "id": "c2"},
    ])]}

    with track_run() as metrics:
        node(state)

    assert metrics.outcomes["allowed"] == 1
    assert metrics.outcomes["denied"] == 1
    assert metrics.tool_calls["free"] == 1
    assert metrics.fabricated_tool_calls == 0  # "bad" exists — a policy block, not a fabrication


def test_governance_counts_fabricated_tools():
    engine = PolicyEngine([Tool("real", lambda **_: "ok", Verdict.AUTO_ALLOW)])
    node = Governance(lambda: engine)
    state = {"messages": [AIMessage(content="", tool_calls=[
        {"name": "ghost_tool", "args": {}, "id": "c1"},
    ])]}

    with track_run() as metrics:
        node(state)

    assert metrics.outcomes["denied"] == 1
    assert metrics.fabricated_tool_calls == 1
    assert metrics.as_row()["fabricated_tool_calls"] == 1


def test_judge_and_worker_emit(monkeypatch):
    monkeypatch.setattr(tagents, "get_memory", lambda: FakeMemory())
    monkeypatch.setattr(tagents, "chat_model", lambda role: FakeLLM("retry"))
    monkeypatch.setattr(tagents, "_worker_tools", lambda: [])
    monkeypatch.setattr(tagents, "_worker_llm", lambda tools: FakeLLM("done"))

    with track_run() as metrics:
        tagents.worker({"task": "t", "messages": [], "iterations": 0})
        tagents.judge({"task": "t", "worker_output": "x",
                       "inspector_critique": "flawed", "messages": []})

    assert metrics.cycles == 1
    assert metrics.verdicts == ["retry"]

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from src.tribunal.agents import parse_verdict
from src.tribunal.graph import after_worker, _route_verdict

_MAX_TOOL_ROUNDS = 8  # the env default after_worker reads per call


@pytest.mark.parametrize("text,expected", [
    ("accept", "accept"),
    ("Accept.", "accept"),
    ('"retry"', "retry"),
    ("I think we should escalate this one.", "escalate"),
    ("ACCEPT\n", "accept"),
])
def test_parse_verdict_tolerates_noise(text, expected):
    assert parse_verdict(text) == expected


@pytest.mark.parametrize("text", [
    "",
    "the solution is correct",
    "accept or retry, hard to say",
])
def test_parse_verdict_escalates_when_ambiguous(text):
    assert parse_verdict(text) == "escalate"


def _state(verdict, iterations, max_iterations=3):
    return {"judge_verdict": verdict, "iterations": iterations, "max_iterations": max_iterations}


def test_accept_on_final_iteration_is_accepted():
    assert _route_verdict(_state("accept", 3)) == "accept"


def test_retry_within_budget():
    assert _route_verdict(_state("retry", 1)) == "retry"


def test_retry_past_budget_escalates():
    assert _route_verdict(_state("retry", 3)) == "escalate"


def test_explicit_escalate():
    assert _route_verdict(_state("escalate", 1)) == "escalate"


def _tool_round(n):
    """One worker↔governance round-trip: a tool-calling AI message + its result."""
    return [
        AIMessage(content="", tool_calls=[{"name": "run_python", "args": {"code": "x"}, "id": f"c{n}"}]),
        ToolMessage(content="Command ran with no output.", tool_call_id=f"c{n}", name="run_python"),
    ]


def _looping_state(rounds, cycle_start=0):
    """A cycle ending on a fresh tool call after `rounds` completed round-trips."""
    messages = [m for n in range(rounds) for m in _tool_round(n)]
    messages.append(AIMessage(content="", tool_calls=[{"name": "run_python", "args": {"code": "x"}, "id": "cn"}]))
    return {"messages": messages, "cycle_start": cycle_start}


def test_final_answer_goes_to_inspector():
    assert after_worker({"messages": [AIMessage(content="done")], "cycle_start": 0}) == "inspector"


def test_tool_call_within_cap_goes_to_governance():
    assert after_worker(_looping_state(rounds=1)) == "governance"


def test_tool_round_cap_cuts_cycle_to_inspector():
    # The regression this guards: a model re-issuing the same silent call forever.
    assert after_worker(_looping_state(rounds=_MAX_TOOL_ROUNDS)) == "inspector"


def test_tool_round_cap_counts_only_the_current_cycle():
    # Rounds spent in earlier cycles (before cycle_start) don't count against this one.
    state = _looping_state(rounds=_MAX_TOOL_ROUNDS)
    state["cycle_start"] = len(state["messages"]) - 1
    assert after_worker(state) == "governance"

import os

from langgraph.graph import END, START, StateGraph

from src.modules.logger import logger
from src.tools.policy import default_governance

from .agents import escalate, inspector, judge, worker
from .state import TribunalState

# Shared with the agent: sandboxed run_python/run_shell plus host-side web search,
# so the worker can research and the inspector can adversarially check its findings.
_governance = default_governance()

def after_worker(state: TribunalState) -> str:
    # Hard ceiling on worker ↔ governance round-trips within one cycle. A model
    # that keeps re-issuing the same call (e.g. code with no print, so every
    # result is empty) would otherwise loop forever — observed with qwen2.5, and
    # LangGraph's recursion limit did not intervene. At the cap the cycle is cut
    # to the inspector, which critiques the incomplete work; the verdict path
    # takes over. Read per call so a settings change applies without a restart.
    max_tool_rounds = int(os.getenv("MAX_TOOL_ROUNDS", "8"))
    messages = state.get("messages", [])
    if not (messages and getattr(messages[-1], "tool_calls", None)):
        return "inspector"
    rounds = sum(
        1 for m in messages[state.get("cycle_start", 0):] if getattr(m, "tool_calls", None)
    )
    if rounds > max_tool_rounds:
        logger.warning(
            "Worker — tool-round cap (%d) reached this cycle, cutting to inspector",
            max_tool_rounds,
        )
        return "inspector"
    return "governance"


def _route_verdict(state: TribunalState) -> str:
    # An accepted solution is accepted even on the final iteration; the budget
    # ceiling only converts further retries into escalation.
    verdict = state.get("judge_verdict", "")
    if verdict == "accept":
        return "accept"
    if verdict == "retry" and state.get("iterations", 0) < state.get("max_iterations", 3):
        return "retry"
    return "escalate"


def build(checkpointer=None):
    # No checkpointer by default: the tribunal runs as an embeddable subgraph
    # (or headless in the benchmark) and inherits the parent graph's
    # checkpointer, which is what lets a governance interrupt raised inside a
    # delegated run surface and resume at the top level. A standalone run that
    # needs its own persistence passes one in (e.g. MemorySaver()).
    graph = StateGraph(TribunalState)

    graph.add_node("worker", worker)
    graph.add_node("governance", _governance)
    graph.add_node("inspector", inspector)
    graph.add_node("judge", judge)
    graph.add_node("escalate", escalate)

    graph.add_edge(START, "worker")
    graph.add_conditional_edges("worker", after_worker, {"governance": "governance", "inspector": "inspector"})
    graph.add_edge("governance", "worker")
    graph.add_edge("inspector", "judge")
    graph.add_conditional_edges("judge", _route_verdict, {"accept": END, "retry": "worker", "escalate": "escalate"})
    graph.add_edge("escalate", END)

    return graph.compile(checkpointer=checkpointer)

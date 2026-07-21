# The governance node's two-phase contract: every interrupt() is raised before
# any tool executes, so LangGraph's node replay on resume can never run a tool
# twice, or run one before a pending approval is decided. Exercised through a
# real compiled graph with a checkpointer — the replay behavior is the point.

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.types import Command

from src.classes import PolicyEngine, Rule, Tool, Verdict
from src.modules.governance import Governance


class _CountingFn:
    """Tool fn that counts invocations — proof of when (and how often) phase 2 ran."""

    def __init__(self, result: str | list = "ran"):
        self.calls = 0
        self.result = result

    def __call__(self, **_):
        self.calls += 1
        return self.result


def _graph(tools: list[Tool]):
    engine = PolicyEngine(tools)
    builder = StateGraph(MessagesState)
    builder.add_node("governance", Governance(lambda: engine))
    builder.add_edge(START, "governance")
    builder.add_edge("governance", END)
    return builder.compile(checkpointer=MemorySaver())


def _call(name: str, args: dict | None = None, id: str = "c1") -> dict:
    return {"name": name, "args": args or {}, "id": id}


def _invoke(graph, tool_calls: list[dict], config):
    return graph.invoke({"messages": [AIMessage(content="", tool_calls=tool_calls)]}, config)


def _tool_messages(result) -> dict[str, str | list]:
    return {m.tool_call_id: m.content for m in result["messages"] if isinstance(m, ToolMessage)}


_CFG = {"configurable": {"thread_id": "t"}}


def test_auto_allow_executes_once_and_returns_result():
    fn = _CountingFn("tool output")
    graph = _graph([Tool("free", fn, Verdict.AUTO_ALLOW)])

    result = _invoke(graph, [_call("free", {"x": 1})], _CFG)

    assert fn.calls == 1
    assert _tool_messages(result) == {"c1": "tool output"}


def test_auto_deny_blocks_without_executing():
    fn = _CountingFn()
    tool = Tool("shell", fn, Verdict.AUTO_ALLOW,
                rules=[Rule(lambda _: True, "blocked pattern", Verdict.AUTO_DENY)])

    result = _invoke(_graph([tool]), [_call("shell")], _CFG)

    assert fn.calls == 0
    assert _tool_messages(result) == {"c1": "Blocked by Governance: blocked pattern"}


def test_unregistered_tool_gets_blocked_tool_message():
    result = _invoke(_graph([]), [_call("hallucinated")], _CFG)

    (content,) = _tool_messages(result).values()
    assert content == "Blocked by Governance: tool not in approved registry"


def test_content_block_lists_pass_through_unstringified():
    # load_image returns image content blocks; governance must not str() them
    blocks = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]
    graph = _graph([Tool("load_image", _CountingFn(blocks), Verdict.AUTO_ALLOW)])

    result = _invoke(graph, [_call("load_image")], _CFG)

    assert _tool_messages(result) == {"c1": blocks}


def test_approval_interrupts_before_any_execution():
    gated, free = _CountingFn("gated ran"), _CountingFn("free ran")
    graph = _graph([
        Tool("gated", gated, Verdict.REQUIRE_APPROVAL),
        Tool("free", free, Verdict.AUTO_ALLOW),
    ])

    result = _invoke(graph, [_call("free", id="c1"), _call("gated", {"path": "/etc"}, id="c2")], _CFG)

    # Suspended on the gated call — and the auto-allowed one must NOT have run
    # yet either, or replay-on-resume would execute it a second time.
    assert "__interrupt__" in result
    assert result["__interrupt__"][0].value == {"tool": "gated", "args": {"path": "/etc"}, "untrusted_from": ""}
    assert gated.calls == 0 and free.calls == 0

    result = graph.invoke(Command(resume="Y"), _CFG)

    assert gated.calls == 1 and free.calls == 1
    assert _tool_messages(result) == {"c1": "free ran", "c2": "gated ran"}


def test_rejection_returns_message_without_executing():
    fn = _CountingFn()
    graph = _graph([Tool("gated", fn, Verdict.REQUIRE_APPROVAL)])

    _invoke(graph, [_call("gated")], _CFG)
    result = graph.invoke(Command(resume="no"), _CFG)

    assert fn.calls == 0
    assert _tool_messages(result) == {"c1": "Tool execution rejected by user"}


def test_multiple_approvals_resolve_before_phase_two_runs_each_tool_once():
    a, b = _CountingFn("a ran"), _CountingFn("b ran")
    graph = _graph([
        Tool("a", a, Verdict.REQUIRE_APPROVAL),
        Tool("b", b, Verdict.REQUIRE_APPROVAL),
    ])

    _invoke(graph, [_call("a", id="c1"), _call("b", id="c2")], _CFG)
    mid = graph.invoke(Command(resume="yes"), _CFG)  # approves a; node replays, suspends on b

    # Still phase 1: a is approved but must not execute until every decision is in
    assert "__interrupt__" in mid
    assert mid["__interrupt__"][0].value == {"tool": "b", "args": {}, "untrusted_from": ""}
    assert a.calls == 0 and b.calls == 0

    result = graph.invoke(Command(resume="no"), _CFG)

    # Two replays of the node, yet the approved tool ran exactly once
    assert a.calls == 1 and b.calls == 0
    assert _tool_messages(result) == {"c1": "a ran", "c2": "Tool execution rejected by user"}


def test_session_grant_skips_later_interrupts_for_that_tool():
    from src.modules.governance import session_grants

    fn = _CountingFn("ran")
    graph = _graph([Tool("gated", fn, Verdict.REQUIRE_APPROVAL)])
    grants: set[str] = set()

    with session_grants(grants):
        _invoke(graph, [_call("gated", id="c1")], _CFG)
        result = graph.invoke(Command(resume="session"), _CFG)
        assert _tool_messages(result) == {"c1": "ran"}
        assert grants == {"gated"}

        # Second call: no interrupt, executes straight through on the grant
        result = _invoke(graph, [_call("gated", id="c2")], _CFG)
        assert "__interrupt__" not in result
        assert _tool_messages(result)["c2"] == "ran"
        assert fn.calls == 2


def test_abort_answers_calls_without_executing():
    import threading

    from src.modules.abort import abortable

    fn = _CountingFn()
    graph = _graph([Tool("free", fn, Verdict.AUTO_ALLOW)])
    event = threading.Event()
    event.set()

    with abortable(event):
        result = _invoke(graph, [_call("free")], _CFG)

    assert fn.calls == 0
    assert _tool_messages(result) == {"c1": "Not executed: run stopped by user"}

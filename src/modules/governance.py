# Governance node. Evaluates each tool call against the PolicyEngine and executes
# the approved ones. The policy is injected as a provider rather than an instance:
# sandbox tools are discovered dynamically from the session's MCP skill servers,
# so the registry only exists once a sandbox is active — the provider assembles
# it fresh on each evaluation (cheap: discovery is cached per session).


from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable

from langchain_core.messages import ToolMessage
from langgraph.types import interrupt  # Interrupt the graph and ask the user for approval

from src.classes import ToolCall, Verdict, PolicyEngine
from .abort import aborted
from .logger import logger
from .metrics import emit_fabricated_tool, emit_tool_call


def _to_content(result) -> str | list:
    """ToolMessage content: content-block lists (e.g. load_image's image block)
    pass through untouched, everything else is stringified."""
    return result if isinstance(result, list) else str(result)


# Session-scoped approval grants: "approve for session" adds the tool name here
# and later calls skip the interrupt. The set is owned by the session (UI/CLI)
# and bound per request, same pattern as the sandbox ContextVar.
_grants: ContextVar[set[str] | None] = ContextVar("session_grants", default=None)


@contextmanager
def session_grants(grants: set[str]):
    """Bind a session's approval-grant set for the current context."""
    token = _grants.set(grants)
    try:
        yield grants
    finally:
        _grants.reset(token)


def _granted(name: str) -> bool:
    grants = _grants.get()
    return grants is not None and name in grants


def _grant(name: str) -> None:
    grants = _grants.get()
    if grants is not None:
        grants.add(name)


def _untrusted_provenance() -> str:
    """Where untrusted external content entered this session, if anywhere —
    shown in the approval dialog so the user knows the request may have been
    steered by injected content."""
    from .web_search import get_active_search, WebSearchNotActive

    try:
        return get_active_search().taint or ""
    except WebSearchNotActive:
        return ""


class Governance:
    def __init__(self, policy_provider: Callable[[], PolicyEngine]):
        self._policy_provider = policy_provider

    def __call__(self, state: dict) -> dict:
        policy = self._policy_provider()
        last = state["messages"][-1]
        calls = [ToolCall(name=rc["name"], args=rc["args"]) for rc in last.tool_calls]
        evaluations = [policy.evaluate(call) for call in calls]

        # Phase 1: collect user decisions. All interrupt() calls must happen
        # before any tool executes — LangGraph replays this whole node on every
        # resume and only interrupt() return values are cached, so anything
        # executed before a pending interrupt would run again on each replay.
        approvals: dict[int, str] = {}
        for i, (call, (verdict, _)) in enumerate(zip(calls, evaluations)):
            if verdict != Verdict.REQUIRE_APPROVAL:
                continue
            if _granted(call.name):
                approvals[i] = "session-grant"
                continue
            logger.debug(f"[Governance] Awaiting approval of {call.to_json()}")
            decision = str(interrupt({
                "tool": call.name,
                "args": call.args,
                "untrusted_from": _untrusted_provenance(),
            })).strip().lower()
            if decision == "session":
                _grant(call.name)
            approvals[i] = decision

        # Phase 2: execute. Only reached once every interrupt has a decision,
        # so each tool runs exactly once.
        tool_results: list[ToolMessage] = []
        for i, (raw_call, call, (verdict, reason)) in enumerate(zip(last.tool_calls, calls, evaluations)):
            content = self._handle(policy, call, verdict, reason, approvals.get(i))
            tool_results.append(ToolMessage(content=content, tool_call_id=raw_call["id"], name=call.name))

        return {"messages": tool_results}

    def _handle(self, policy: PolicyEngine, call: ToolCall, verdict: Verdict, reason: str, decision: str | None) -> str | list:
        if aborted():  # Stop pressed: answer every pending call without executing
            logger.info(f"[Governance] {call.name} not executed: run stopped by user")
            return "Not executed: run stopped by user"

        if verdict == Verdict.AUTO_DENY:
            emit_tool_call(call.name, "denied")
            if not policy.knows(call.name):
                emit_fabricated_tool()  # hallucinated capability, not a policy block
            logger.warning(f"[Governance] Blocked {call.name} for: {reason} | {call.to_json()}")
            return f"Blocked by Governance: {reason}"

        if verdict == Verdict.AUTO_ALLOW:
            emit_tool_call(call.name, "allowed")
            logger.debug(f"[Governance] Auto-allowed {call.name} | {call.to_json()}")
            return _to_content(policy.get_fn(call.name)(**call.args))

        if decision in ("yes", "y", "once", "session", "session-grant"):
            emit_tool_call(call.name, "approved")
            result = _to_content(policy.get_fn(call.name)(**call.args))
            scope = " (session grant)" if decision in ("session", "session-grant") else ""
            logger.info(f"[Governance] {call.name} approved{scope} | result: {str(result)[:200]}")
            return result

        emit_tool_call(call.name, "rejected")
        logger.info(f"[Governance] {call.name} rejected by user")
        return "Tool execution rejected by user"

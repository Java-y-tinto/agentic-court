"""Governance policy assembly. Single source of truth for the tools and the
verdict/rules attached to them. The agent and the tribunal share one policy.

Sandbox tools are not hard-coded: they are discovered from the MCP skill
servers inside the active sandbox, so the policy is assembled per governance
call — a sandbox (and therefore the tool registry) only exists at run time,
not at import time."""

import re
from typing import Callable

from src.classes import PolicyEngine, Rule, Tool, Verdict
from src.modules.governance import Governance
from src.modules.sandbox import get_active

from .load_image import load_image
from .shell_security import BLOCKED_SHELL_PATTERNS
from .web_search import web_search


def _matches(pattern: str) -> Callable[[dict], bool]:
    return lambda args: bool(re.search(pattern, str(args), re.IGNORECASE | re.DOTALL))


# Rules layered on specific sandbox tools, keyed by MCP tool name. run_shell
# keeps the blocklist as logged AUTO_DENY defense-in-depth on top of the sandbox.
_SANDBOX_TOOL_RULES: dict[str, list[Rule]] = {
    "run_shell": [
        Rule(_matches(pattern), reason, Verdict.AUTO_DENY)
        for pattern, reason in BLOCKED_SHELL_PATTERNS
    ],
}


def _mcp_fn(name: str) -> Callable[..., str]:
    """Executor for an MCP tool: governance calls this on approval and the call
    is forwarded to the skill server inside the sandbox."""
    def call(**args) -> str:
        return get_active().skills.call_tool(name, args)
    return call


def build_policy(mcp_tool_names: list[str]) -> PolicyEngine:
    """Sandboxed MCP tools default to AUTO_ALLOW — the sandbox itself is the
    security control, so approving commands inside it adds friction, not safety.
    web_search is host-side but auto-allowed: egress is bounded by the rate
    limiting + logging in the WebSearch layer, not by per-call interruption.
    REQUIRE_APPROVAL is reserved for boundary-crossing tools (those that touch
    the host)."""
    tools = [
        Tool(name=name, fn=_mcp_fn(name), default=Verdict.AUTO_ALLOW, rules=_SANDBOX_TOOL_RULES.get(name, []))
        for name in mcp_tool_names
    ]
    tools.append(Tool(name="web_search", fn=web_search.func, default=Verdict.AUTO_ALLOW))
    # Host-side but not boundary-crossing: reads only from the workspace (already
    # the shared surface) and sends nothing anywhere. Bound to the LLM only when
    # the model reports vision (see vision_tools), registered here unconditionally.
    tools.append(Tool(name="load_image", fn=load_image.func, default=Verdict.AUTO_ALLOW))
    return PolicyEngine(tools)


def default_governance() -> Governance:
    """The governance shared by the agent and the tribunal, assembling the
    policy from the active sandbox's MCP tools on each evaluation."""
    return Governance(lambda: build_policy([t.name for t in get_active().skills.tools()]))

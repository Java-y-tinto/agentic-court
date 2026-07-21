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

# User-set per-tool defaults (Policy UI): tool name -> "allow" | "ask" | "deny".
# Rules still evaluate first; an override only replaces the fallback verdict.
_LEVEL_VERDICTS = {
    "allow": Verdict.AUTO_ALLOW,
    "ask": Verdict.REQUIRE_APPROVAL,
    "deny": Verdict.AUTO_DENY,
}
_overrides: dict[str, str] = {}


def set_tool_default(name: str, level: str) -> None:
    """Override a tool's default verdict ("allow"/"ask"/"deny"); any other
    value resets it to the built-in default."""
    if level in _LEVEL_VERDICTS:
        _overrides[name] = level
    else:
        _overrides.pop(name, None)


def tool_default(name: str, builtin: str = "allow") -> str:
    return _overrides.get(name, builtin)


def _default_for(name: str) -> Verdict:
    return _LEVEL_VERDICTS.get(_overrides.get(name, ""), Verdict.AUTO_ALLOW)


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
        Tool(name=name, fn=_mcp_fn(name), default=_default_for(name), rules=_SANDBOX_TOOL_RULES.get(name, []))
        for name in mcp_tool_names
    ]
    tools.append(Tool(name="web_search", fn=web_search.func, default=_default_for("web_search")))
    # Host-side but not boundary-crossing: reads only from the workspace (already
    # the shared surface) and sends nothing anywhere. Bound to the LLM only when
    # the model reports vision (see vision_tools), registered here unconditionally.
    tools.append(Tool(name="load_image", fn=load_image.func, default=_default_for("load_image")))
    return PolicyEngine(tools)


def default_governance() -> Governance:
    """The governance shared by the agent and the tribunal, assembling the
    policy from the active sandbox's MCP tools on each evaluation."""
    return Governance(lambda: build_policy([t.name for t in get_active().skills.tools()]))

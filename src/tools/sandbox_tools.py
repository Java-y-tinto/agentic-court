"""Sandbox tooling, discovered dynamically from the MCP skill servers running
inside the active sandbox (one isolated server per file in src/MCP/skills/,
mounted read-only at /opt/mcp). Nothing is hard-coded here: dropping a new
skill file into src/MCP/skills/ adds its tools to the agent and the tribunal
worker on the next session."""

from src.modules.sandbox import get_active

# Shared tail of the agent and worker system prompts (commit 511ab0f added it to
# both): the one-tool-at-a-time discipline is deliberately identical for every
# role that binds session tools, so it lives once, next to describe_tools.
TOOL_DISCIPLINE = (
    "Call ONE tool at a time and read its result before deciding the next step; "
    "only combine calls in a single turn when neither depends on the other's "
    "result. Use only the tools listed at the end of this prompt — never assume "
    "another tool exists. The sandbox Python has the standard library only: do "
    "not import third-party packages."
)


def with_tool_list(system: str, tools: list) -> str:
    """A system prompt with the session's discovered tools appended. Weak local
    models trust prompt text over bound schemas, so the names ride in both."""
    tool_list = describe_tools(tools)
    if not tool_list:
        return system
    return f"{system}\n\nThe definitive list of tools available this session:\n{tool_list}"


def sandbox_tool_schemas() -> list[dict]:
    """Tool schemas in the shape bind_tools accepts, one per discovered MCP tool."""
    return [
        {"name": t.name, "description": t.description or "", "parameters": t.inputSchema}
        for t in get_active().skills.tools()
    ]


def describe_tools(tools: list) -> str:
    """One "- name: description" line per tool (dict schemas or LangChain tools),
    for injection into system prompts. Weak local models plan around prompt text
    more than bound schemas — an explicit list stops them claiming a tool doesn't
    exist (deepseek-r1) or inventing ones that don't (qwen2.5)."""
    lines = []
    for t in tools:
        name = t["name"] if isinstance(t, dict) else t.name
        desc = ((t["description"] if isinstance(t, dict) else t.description) or "").strip()
        first_line = desc.splitlines()[0] if desc else ""
        lines.append(f"- {name}: {first_line}" if first_line else f"- {name}")
    return "\n".join(lines)

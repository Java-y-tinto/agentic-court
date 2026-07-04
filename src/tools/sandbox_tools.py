"""Sandbox tooling, discovered dynamically from the MCP skill servers running
inside the active sandbox (one isolated server per file in src/MCP/skills/,
mounted read-only at /opt/mcp). Nothing is hard-coded here: dropping a new
skill file into src/MCP/skills/ adds its tools to the agent and the tribunal
worker on the next session."""

from src.modules.sandbox import get_active


def sandbox_tool_schemas() -> list[dict]:
    """Tool schemas in the shape bind_tools accepts, one per discovered MCP tool."""
    return [
        {"name": t.name, "description": t.description or "", "parameters": t.inputSchema}
        for t in get_active().skills.tools()
    ]

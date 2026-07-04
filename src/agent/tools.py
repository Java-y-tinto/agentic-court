from langchain_core.tools import tool

from src.tools.load_image import vision_tools
from src.tools.sandbox_tools import sandbox_tool_schemas
from src.tools.web_search import web_search

# Threshold below which the model should just answer / use a sandbox tool, and
# above which it should delegate — kept in the prompt, not enforced here.

DELEGATE_TOOL_NAME = "delegate_to_tribunal"


@tool
def delegate_to_tribunal(task: str) -> str:
    """Hand a single, self-contained task to the adversarial tribunal (a
    worker/inspector/judge loop) when it is too complex, error-prone, or
    correctness-critical to do reliably in one shot. Describe the task fully and
    self-containedly; the tribunal does not see this conversation. Returns the
    tribunal's verdict and final output."""
    # Never executed: the graph router intercepts this call and routes it to the
    # delegate node, which runs the tribunal subgraph. Present only so the model
    # sees the tool schema.
    raise RuntimeError("delegate_to_tribunal must be handled by the delegate node")


def agent_tools() -> list:
    """The agent's toolset for the active session: sandboxed skills discovered
    from the MCP servers (the agent is contained and governed identically to the
    tribunal — it is not a trusted layer) plus the host-side boundary tools:
    web_search, run by governance, and the delegation pseudo-tool. Resolved per
    call because the skill registry only exists while a sandbox is active."""
    return [*sandbox_tool_schemas(), web_search, *vision_tools(), delegate_to_tribunal]

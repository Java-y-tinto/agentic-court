# Tool-name injection: the session's discovered tools are listed in the agent
# and worker system prompts, because weak local models trust prompt text over
# bound schemas (observed: deepseek-r1 claiming read_pdf didn't exist, qwen2.5
# inventing a `summarize` library).

from langchain_core.messages import HumanMessage

import src.agent.agent as aagent
import src.tribunal.agents as tagents
from src.tools.sandbox_tools import describe_tools
from src.tools.web_search import web_search
from tests.test_memory_hooks import FakeLLM, FakeMemory, _prompt_text


def test_describe_tools_handles_schemas_and_langchain_tools():
    schema = {"name": "read_pdf", "description": "Extract text from a PDF.\nDetails...", "parameters": {}}
    listing = describe_tools([schema, web_search])

    assert "- read_pdf: Extract text from a PDF." in listing
    assert "Details" not in listing  # only the first description line
    assert "- web_search:" in listing


def test_describe_tools_empty():
    assert describe_tools([]) == ""


def test_agent_prompt_lists_session_tools(monkeypatch):
    llm = FakeLLM("answer")
    monkeypatch.setattr(aagent, "get_memory", lambda: FakeMemory())
    monkeypatch.setattr(aagent, "chat_model", lambda role: llm)
    monkeypatch.setattr(
        aagent, "agent_tools",
        lambda: [{"name": "read_pdf", "description": "Extract text from a PDF", "parameters": {}}],
    )

    aagent.agent({"messages": [HumanMessage(content="summarize my pdf", id="h1")]})

    system = llm.prompts[0][0]["content"]
    assert "definitive list of tools available this session" in system
    assert "- read_pdf: Extract text from a PDF" in system
    assert "Call ONE tool at a time" in system


def test_worker_prompt_lists_session_tools(monkeypatch):
    llm = FakeLLM("done")
    monkeypatch.setattr(tagents, "get_memory", lambda: FakeMemory())
    monkeypatch.setattr(
        tagents, "_worker_tools",
        lambda: [{"name": "read_pdf", "description": "Extract text from a PDF", "parameters": {}}],
    )
    monkeypatch.setattr(tagents, "_worker_llm", lambda tools: llm)

    tagents.worker({"task": "summarize the pdf", "messages": [], "iterations": 0})

    system = llm.prompts[0][0]["content"]
    assert "- read_pdf: Extract text from a PDF" in system
    assert "Call ONE tool at a time" in system

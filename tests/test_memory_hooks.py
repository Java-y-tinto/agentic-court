# Memory integration: what the tribunal and the agent recall into their
# prompts and record back, with the store and the LLMs faked out.

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage

import src.agent.agent as aagent
import src.tribunal.agents as tagents
from src.modules.memory import Recalled


class FakeMemory:
    def __init__(self, solutions=(), critiques=()):
        self.solutions = list(solutions)
        self.critiques = list(critiques)
        self.recorded = []

    def recall_solutions(self, task, k=2):
        return list(self.solutions)

    def recall_critiques(self, task, k=2):
        return list(self.critiques)

    def record_solution(self, task, output, **kwargs):
        self.recorded.append(("solution", task, output, kwargs))

    def record_critique(self, task, critique, verdict):
        self.recorded.append(("critique", task, critique, verdict))


class FakeLLM:
    """Returns queued responses; records every prompt it was invoked with."""

    def __init__(self, *contents):
        self.queue = [AIMessage(content=c) if isinstance(c, str) else c for c in contents]
        self.prompts = []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.prompts.append(messages)
        return self.queue.pop(0)


def _recalled(payload, source="tribunal"):
    return Recalled(task="past task", payload=payload, source=source, distance=0.1)


def _prompt_text(prompt):
    return "\n".join(
        str(m.get("content", "") if isinstance(m, dict) else getattr(m, "content", ""))
        for m in prompt
    )


# --- tribunal -----------------------------------------------------------------

def test_worker_injects_recalled_solutions(monkeypatch):
    mem = FakeMemory(solutions=[_recalled("use sorted()")])
    llm = FakeLLM("done")
    monkeypatch.setattr(tagents, "get_memory", lambda: mem)
    monkeypatch.setattr(tagents, "_worker_tools", lambda: [])
    monkeypatch.setattr(tagents, "_worker_llm", lambda tools: llm)

    updates = tagents.worker({"task": "sort a csv", "messages": [], "iterations": 0})

    assert "[MEMORY" in updates["memory_context"]
    assert "use sorted()" in _prompt_text(llm.prompts[0])


def test_worker_skips_recall_on_continuation(monkeypatch):
    mem = FakeMemory(solutions=[_recalled("use sorted()")])
    llm = FakeLLM("done")
    monkeypatch.setattr(tagents, "get_memory", lambda: mem)
    monkeypatch.setattr(tagents, "_worker_tools", lambda: [])
    monkeypatch.setattr(tagents, "_worker_llm", lambda tools: llm)
    continuation = [AIMessage(content="", tool_calls=[{"name": "run_python", "args": {}, "id": "c1"}]),
                    ToolMessage(content="42", tool_call_id="c1")]

    updates = tagents.worker({"task": "sort a csv", "messages": continuation, "iterations": 1})

    assert "memory_context" not in updates


def test_inspector_gets_past_flaw_patterns(monkeypatch):
    mem = FakeMemory(critiques=[_recalled("missed the header row")])
    llm = FakeLLM("looks wrong")
    monkeypatch.setattr(tagents, "get_memory", lambda: mem)
    monkeypatch.setattr(tagents, "chat_model", lambda role: llm)

    tagents.inspector({"task": "sort a csv", "worker_output": "sorted it", "messages": []})

    text = _prompt_text(llm.prompts[0])
    assert "Flaw found: missed the header row" in text


def test_judge_records_accepted_solution(monkeypatch):
    mem = FakeMemory()
    monkeypatch.setattr(tagents, "get_memory", lambda: mem)
    monkeypatch.setattr(tagents, "chat_model", lambda role: FakeLLM("accept"))

    tagents.judge({"task": "sort a csv", "worker_output": "the solution",
                   "inspector_critique": "correct", "iterations": 2, "messages": []})

    kind, task, output, kwargs = mem.recorded[0]
    assert (kind, task, output) == ("solution", "sort a csv", "the solution")
    assert kwargs["source"] == "tribunal"
    assert kwargs["iterations"] == 2


def test_judge_records_critique_on_retry_and_escalate(monkeypatch):
    for verdict in ("retry", "escalate"):
        mem = FakeMemory()
        monkeypatch.setattr(tagents, "get_memory", lambda m=mem: m)
        monkeypatch.setattr(tagents, "chat_model", lambda role, v=verdict: FakeLLM(v))

        tagents.judge({"task": "sort a csv", "worker_output": "bad",
                       "inspector_critique": "missed header", "messages": []})

        assert mem.recorded == [("critique", "sort a csv", "missed header", verdict)]


# --- agent --------------------------------------------------------------------

def _patch_agent(monkeypatch, mem, llm):
    monkeypatch.setattr(aagent, "get_memory", lambda: mem)
    monkeypatch.setattr(aagent, "chat_model", lambda role: llm)
    monkeypatch.setattr(aagent, "agent_tools", lambda: [])


def test_agent_injects_recall_and_stores_tool_backed_answer(monkeypatch):
    mem = FakeMemory(solutions=[_recalled("past answer", source="agent")])
    llm = FakeLLM("final answer")
    _patch_agent(monkeypatch, mem, llm)
    messages = [
        HumanMessage(content="crunch the numbers", id="h1"),
        AIMessage(content="", id="a1", tool_calls=[{"name": "run_python", "args": {}, "id": "c1"}]),
        ToolMessage(content="42", tool_call_id="c1", id="t1"),
    ]

    updates = aagent.agent({"messages": messages})

    assert "past answer" in _prompt_text(llm.prompts[0])
    assert mem.recorded == [("solution", "crunch the numbers", "final answer",
                             {"source": "agent", "model": aagent.active_selection().model})]
    assert updates["messages"][-1].content == "final answer"


def test_agent_does_not_store_chitchat(monkeypatch):
    mem = FakeMemory()
    llm = FakeLLM("hello!")
    _patch_agent(monkeypatch, mem, llm)

    aagent.agent({"messages": [HumanMessage(content="hi", id="h1")]})

    assert mem.recorded == []


def test_agent_compresses_old_turns_over_budget(monkeypatch):
    mem = FakeMemory()
    llm = FakeLLM("the summary", "new answer")  # first invoke summarizes, second answers
    _patch_agent(monkeypatch, mem, llm)
    monkeypatch.setattr(aagent, "_MAX_CONTEXT_TOKENS", 10)
    messages = [
        HumanMessage(content="first question " + "x" * 100, id="h1"),
        AIMessage(content="first answer " + "y" * 100, id="a1"),
        HumanMessage(content="second question", id="h2"),
    ]

    updates = aagent.agent({"messages": messages})

    assert updates["summary"] == "the summary"
    removed = [m for m in updates["messages"] if isinstance(m, RemoveMessage)]
    assert {m.id for m in removed} == {"h1", "a1"}
    # the answering prompt carries the summary but not the removed turns
    answer_prompt = _prompt_text(llm.prompts[1])
    assert "the summary" in answer_prompt
    assert "first question" not in answer_prompt


def test_agent_under_budget_keeps_transcript_verbatim(monkeypatch):
    mem = FakeMemory()
    llm = FakeLLM("answer")
    _patch_agent(monkeypatch, mem, llm)

    updates = aagent.agent({"messages": [HumanMessage(content="hi", id="h1")]})

    assert "summary" not in updates
    assert not any(isinstance(m, RemoveMessage) for m in updates["messages"])

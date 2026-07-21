"""UI-layer logic in app.py: rendering streamed graph updates into chat steps,
and the symlink-safe workspace listing (a security property — the agent controls
the workspace and could plant links to host paths)."""

import os
from types import SimpleNamespace

from langchain_core.messages import AIMessage, ToolMessage

import gradio_prototype


def _tool_call_msg(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": "c1"}])


# --- _render_update -------------------------------------------------------------

def test_agent_tool_call_renders_titled_step():
    update = {"agent": {"messages": [_tool_call_msg("run_python", code="print(1)")]}}
    steps = gradio_prototype._render_update((), update)
    assert len(steps) == 1
    assert steps[0]["metadata"]["title"] == "Agent → run_python"
    assert "print(1)" in steps[0]["content"]


def test_agent_final_answer_is_not_a_step():
    # The final reply is appended by _advance; rendering it here would duplicate it.
    assert gradio_prototype._render_update((), {"agent": {"messages": [AIMessage(content="done")]}}) == []


def test_tribunal_namespace_prefixes_and_clips_tool_results():
    result = ToolMessage(content="x" * (gradio_prototype._STEP_CLIP + 500), tool_call_id="c1", name="run_python")
    steps = gradio_prototype._render_update(("delegate:abc",), {"governance": {"messages": [result]}})
    assert steps[0]["metadata"]["title"] == "Tribunal · Tool result — run_python"
    assert steps[0]["content"].endswith("… (truncated)")
    assert len(steps[0]["content"]) < gradio_prototype._STEP_CLIP + 100


def test_worker_tool_call_and_output_render_as_tribunal_steps():
    update = {"worker": {"messages": [_tool_call_msg("run_shell", command="ls")], "worker_output": "answer"}}
    titles = [s["metadata"]["title"] for s in gradio_prototype._render_update(("delegate:abc",), update)]
    assert titles == ["Tribunal · Worker → run_shell", "Tribunal · Worker — output"]


def test_inspector_judge_and_delegate_steps():
    ns = ("delegate:abc",)
    critique = gradio_prototype._render_update(ns, {"inspector": {"inspector_critique": "flaw found"}})
    assert critique[0]["metadata"]["title"] == "Tribunal · Inspector — critique"

    verdict = gradio_prototype._render_update(ns, {"judge": {"judge_verdict": "accept"}})
    assert verdict[0]["content"] == "Verdict: **accept**"

    summary = ToolMessage(content="Tribunal verdict: accept.", tool_call_id="c2", name="delegate_to_tribunal")
    steps = gradio_prototype._render_update((), {"delegate": {"messages": [summary]}})
    assert steps[0]["metadata"]["title"] == "Tribunal — result"


def test_empty_and_non_dict_updates_render_nothing():
    assert gradio_prototype._render_update(("delegate:abc",), {"escalate": {}}) == []
    assert gradio_prototype._render_update(("delegate:abc",), {"inspector": {"inspector_critique": ""}}) == []
    assert gradio_prototype._render_update((), {"__interrupt__": ({"tool": "load_image"},)}) == []


# --- _workspace_files -----------------------------------------------------------

def _fake_session(workspace):
    return SimpleNamespace(sandbox=SimpleNamespace(workspace=workspace))


def test_workspace_listing_skips_symlinks(tmp_path):
    (tmp_path / "out.txt").write_text("ok")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "deep.txt").write_text("ok")
    os.symlink("/etc/passwd", tmp_path / "evil-file")
    os.symlink("/etc", tmp_path / "evil-dir")

    files = gradio_prototype._workspace_files(_fake_session(tmp_path))

    assert files == sorted([str(tmp_path / "out.txt"), str(tmp_path / "sub" / "deep.txt")])


def test_workspace_listing_without_session_is_empty():
    assert gradio_prototype._workspace_files(None) == []

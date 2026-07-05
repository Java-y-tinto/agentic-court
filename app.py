"""Gradio prototype UI for SentinelAI.

A thin frontend over the same agent graph `main.py` drives. The graph, governance,
and tools are UI-agnostic; this module only wires what Gradio needs that the CLI
got for free:

1. Per-session lifecycle — each browser session gets its own gVisor sandbox and
   web-search budget, started on first message and torn down via gr.State's
   delete_callback when the session ends.
2. Per-request context activation — ContextVars don't cross threads, and Gradio runs
   each handler on a pool thread, so we re-bind the session's sandbox + web search
   around every graph call (Session.active()).
3. The approval gate — governance pauses the graph mid-turn via interrupt(). The CLI
   drained that with a blocking input(); here it becomes an Approve/Reject panel and
   the turn advances by resuming with Command(resume=...).
4. Live turns — the graph is streamed (`stream_mode="updates"`, `subgraphs=True`),
   so agent tool calls and the delegated tribunal's worker/inspector/judge turns
   render in real time as collapsible steps instead of only the final reply.
5. The workspace surface — files dropped on the input box are copied into
   `workspace/<session_id>/`, and a download panel lists what the session produced
   there, skipping symlinks (the agent could plant links to host paths).
"""

import atexit
import os
import queue
import shutil
import signal
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import gradio as gr
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage
from langgraph.types import Command

from src.agent.graph import app
from src.modules.models import ModelSelection, default_selection, use_models
from src.modules.sandbox import Sandbox, cleanup_stale_sandboxes
from src.modules.web_search import WebSearch

load_dotenv()  # TAVILY_API_KEY etc. stay host-side, never enter the sandbox

_WORKSPACE_ROOT = Path(__file__).parent / "workspace"
_SANDBOX_RUNTIME = os.getenv("SANDBOX_RUNTIME", "runsc")
_MAX_WEB_SEARCHES = int(os.getenv("MAX_WEB_SEARCHES", "10"))

# Step contents are for orientation, not archival — long tool output stays in the
# graph state; the chat shows enough to follow along.
_STEP_CLIP = 1500

# Live sessions, so a graceful shutdown (atexit / SIGTERM) can stop their
# sandboxes promptly. A hard kill (SIGKILL) skips this — the startup sweep in
# main() is the catch-all for containers that outlive their process.
_live_sessions: set["Session"] = set()


class Session:
    """One browser session: a live sandbox, a web-search budget, and a graph thread
    keyed by the same id. Created lazily on the first message; closed via the
    gr.State delete_callback when Gradio drops the session."""

    def __init__(self) -> None:
        self.id = str(uuid.uuid4())
        self.config = {"configurable": {"thread_id": self.id}}
        self.sandbox = Sandbox(self.id, _WORKSPACE_ROOT, runtime=_SANDBOX_RUNTIME)
        self.web_search = WebSearch(_MAX_WEB_SEARCHES)
        self.selection = default_selection()  # updated from the UI on each submit
        self.sandbox.start()
        _live_sessions.add(self)

    @contextmanager
    def active(self):
        """Bind this session's sandbox, web search and model selection for the
        current request."""
        with self.sandbox.activate(), self.web_search.activate(), use_models(self.selection):
            yield

    def close(self) -> None:
        self.sandbox.stop()
        _live_sessions.discard(self)


def _shutdown() -> None:
    """Stop every live session's sandbox. Runs on normal exit (atexit) and on
    SIGTERM; idempotent, since close() removes the session from the set."""
    for session in list(_live_sessions):
        session.close()


def _handle_sigterm(signum, frame) -> None:
    _shutdown()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


def _pending_approval(session: Session) -> dict | None:
    """The first tool call awaiting approval in this session's graph state, or None.
    Mirrors main.py's drain check — governance raises one interrupt at a time."""
    snapshot = app.get_state(session.config)
    for task in snapshot.tasks:
        for iv in task.interrupts:
            return iv.value  # {"tool": ..., "args": ...}
    return None


def _assistant_reply(session: Session) -> str:
    return app.get_state(session.config).values["messages"][-1].content


# --- Live graph streaming ------------------------------------------------------


def _stream_events(session: Session, graph_input) -> Iterator[tuple[tuple, dict]]:
    """Yield (namespace, update) events from one graph run.

    The run happens on a dedicated thread: Gradio may resume a sync generator on
    a different pool thread at each step, and the sandbox/web-search ContextVars
    set by Session.active() would not follow. Pinning the whole graph run to one
    thread keeps the bindings valid for every node; events cross back over a
    queue, which the UI generator can drain from any thread."""
    events: queue.Queue = queue.Queue()

    def run() -> None:
        try:
            with session.active():
                for event in app.stream(
                    graph_input,
                    config=session.config,
                    stream_mode="updates",
                    subgraphs=True,
                ):
                    events.put(("event", event))
        except Exception as exc:
            events.put(("error", exc))
        finally:
            events.put(("done", None))

    threading.Thread(target=run, daemon=True).start()
    while True:
        kind, payload = events.get()
        if kind == "done":
            return
        if kind == "error":
            raise payload
        yield payload


def _clip(content) -> str:
    text = str(content)
    return text if len(text) <= _STEP_CLIP else f"{text[:_STEP_CLIP]}\n… (truncated)"


def _step(title: str, content: str) -> dict:
    """An intermediate turn, rendered by gr.Chatbot as a collapsible block."""
    return {"role": "assistant", "content": content, "metadata": {"title": title}}


def _render_update(namespace: tuple, update: dict) -> list[dict]:
    """Chat steps for one streamed node update. A non-empty namespace means the
    event came from the delegated tribunal subgraph. The agent's final answer is
    not rendered here — _advance appends it as the regular assistant reply."""
    tribunal = bool(namespace)
    prefix = "Tribunal · " if tribunal else ""
    steps: list[dict] = []
    for node, delta in update.items():
        if not isinstance(delta, dict):  # e.g. __interrupt__ payloads
            continue
        messages = delta.get("messages") or []
        if node in ("agent", "worker"):
            actor = f"{prefix}Worker" if tribunal else "Agent"
            for message in messages:
                for call in getattr(message, "tool_calls", None) or []:
                    steps.append(_step(f"{actor} → {call['name']}", f"```\n{call['args']}\n```"))
            if delta.get("worker_output"):
                steps.append(_step(f"{actor} — output", _clip(delta["worker_output"])))
        elif node == "governance":
            for message in messages:
                steps.append(_step(f"{prefix}Tool result — {message.name}", _clip(message.content)))
        elif node == "inspector" and delta.get("inspector_critique"):
            steps.append(_step("Tribunal · Inspector — critique", _clip(delta["inspector_critique"])))
        elif node == "judge" and delta.get("judge_verdict"):
            steps.append(_step("Tribunal · Judge", f"Verdict: **{delta['judge_verdict']}**"))
        elif node == "delegate":
            for message in messages:
                steps.append(_step("Tribunal — result", _clip(message.content)))
    return steps


# --- Model selection --------------------------------------------------------


def _installed_ollama_models() -> list[str]:
    """Locally installed Ollama models, as dropdown choices. API models are not
    enumerable — they are typed as provider:model (the dropdowns accept custom
    values). Empty if Ollama is unreachable."""
    import ollama

    try:
        listed = ollama.Client(host=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")).list()
        return sorted(m.model for m in listed.models)
    except Exception:
        return []


# --- Workspace surface ----------------------------------------------------------


def _workspace_files(session: Session | None) -> list[str]:
    """Regular files in the session workspace, for the download panel. Symlinks
    are skipped — the agent controls this directory and could plant links to
    host paths; serving one would read through it. os.walk does not follow
    directory symlinks, so linked directories are not descended either."""
    if session is None:
        return []
    files = []
    for root, _dirs, names in os.walk(session.sandbox.workspace):
        for name in names:
            path = Path(root) / name
            if not path.is_symlink():
                files.append(str(path))
    return sorted(files)


def _import_uploads(session: Session, uploads: list[str]) -> list[str]:
    """Copy files dropped on the input box into the session workspace (the only
    host↔agent surface); returns the names now visible at /workspace."""
    names = []
    for upload in uploads:
        source = Path(upload)
        shutil.copy(source, session.sandbox.workspace / source.name)
        names.append(source.name)
    return names


# --- UI handlers ----------------------------------------------------------------

# Handler outputs, in order: chatbot, session_state, approval_group,
# approval_text, msg, files_panel.


def _streaming(history: list[dict], session: Session):
    """UI state while the graph is running: input locked, approval panel hidden."""
    return (
        history,
        session,
        gr.update(visible=False),
        "",
        gr.update(interactive=False, value=None),
        gr.skip(),
    )


def _advance(history: list[dict], session: Session):
    """Render the next UI state after a graph run: either an approval gate (graph
    is paused) or the final assistant reply (graph is done)."""
    pending = _pending_approval(session)
    if pending is not None:
        approval_md = (
            "### Approval required\n"
            f"**Tool:** `{pending['tool']}`\n\n"
            "**Args:**\n```\n"
            f"{pending['args']}\n```"
        )
        return (
            history,
            session,
            gr.update(visible=True),
            approval_md,
            gr.update(interactive=False, value=None),
            _workspace_files(session),
        )

    history = history + [{"role": "assistant", "content": _assistant_reply(session)}]
    return (
        history,
        session,
        gr.update(visible=False),
        "",
        gr.update(interactive=True, value=None),
        _workspace_files(session),
    )


def _run(history: list[dict], session: Session, graph_input):
    """Stream one graph run into the chat, then land on _advance's final state."""
    yield _streaming(history, session)
    try:
        for namespace, update in _stream_events(session, graph_input):
            steps = _render_update(namespace, update)
            if steps:
                history = history + steps
                yield _streaming(history, session)
    except Exception as exc:
        history = history + [{"role": "assistant", "content": f"Error during the run: {exc}"}]
        yield (
            history,
            session,
            gr.update(visible=False),
            "",
            gr.update(interactive=True, value=None),
            _workspace_files(session),
        )
        return
    yield _advance(history, session)


def _selection_from_ui(model_spec: str | None, judge_spec: str | None) -> ModelSelection:
    """The dropdown values as a ModelSelection; blanks fall back to env defaults
    (and a blank judge follows the chosen model, like JUDGE_MODEL does)."""
    model = (model_spec or "").strip() or default_selection().model
    judge = (judge_spec or "").strip() or model
    return ModelSelection(model=model, judge=judge)


def on_submit(
    message: dict,
    history: list[dict],
    session: Session | None,
    model_spec: str | None,
    judge_spec: str | None,
):
    text = (message.get("text") or "").strip()
    uploads = message.get("files") or []
    if not text and not uploads:
        yield history, session, gr.skip(), gr.skip(), gr.update(value=None), gr.skip()
        return

    if session is None:
        try:
            session = Session()
        except Exception as exc:  # sandbox/Docker/gVisor startup is a real boundary
            history = history + [
                {"role": "user", "content": text or "(file upload)"},
                {"role": "assistant", "content": f"Could not start a sandbox session: {exc}"},
            ]
            yield history, None, gr.update(visible=False), "", gr.update(value=None), gr.skip()
            return

    # Re-read on every turn: switching models mid-session takes effect on the
    # next message. Approve/Reject resume with the same session's selection.
    session.selection = _selection_from_ui(model_spec, judge_spec)

    added = _import_uploads(session, uploads)
    history = history + [{"role": "user", "content": text or f"(uploaded {', '.join(added)})"}]

    if not text:  # files only: nothing to run, just confirm the copy
        history = history + [{"role": "assistant", "content": f"Added to /workspace: {', '.join(added)}"}]
        yield (
            history,
            session,
            gr.update(visible=False),
            "",
            gr.update(value=None),
            _workspace_files(session),
        )
        return

    prompt = text
    if added:
        prompt += f"\n\n[The user added these files to /workspace: {', '.join(added)}]"
    yield from _run(history, session, {"messages": [HumanMessage(prompt)]})


def on_approve(history: list[dict], session: Session):
    yield from _run(history, session, Command(resume="yes"))


def on_reject(history: list[dict], session: Session):
    yield from _run(history, session, Command(resume="no"))


def build_ui() -> gr.Blocks:
    with gr.Blocks(title="SentinelAI") as demo:
        gr.Markdown("# SentinelAI\nLocal multi-agent tribunal — every host boundary "
                    "crossing needs your approval.")

        # Holds the live Session object; close it when the browser session ends.
        session_state = gr.State(
            value=None,
            delete_callback=lambda s: s.close() if s is not None else None,
        )

        with gr.Row():
            with gr.Column(scale=3):
                chatbot = gr.Chatbot(height=460, label="Conversation")

                with gr.Group(visible=False) as approval_group:
                    approval_text = gr.Markdown()
                    with gr.Row():
                        approve_btn = gr.Button("Approve", variant="primary")
                        reject_btn = gr.Button("Reject", variant="stop")

                msg = gr.MultimodalTextbox(
                    placeholder="Ask SentinelAI… (drop files here to add them to /workspace)",
                    show_label=False,
                    autofocus=True,
                    file_count="multiple",
                    sources=["upload"],
                )
            with gr.Column(scale=1):
                defaults = default_selection()
                local_models = _installed_ollama_models()
                model_dd = gr.Dropdown(
                    label="Model",
                    choices=sorted({*local_models, defaults.model}),
                    value=defaults.model,
                    allow_custom_value=True,
                    info="Bare names run on local Ollama; API models as provider:model "
                         "(openai:…, anthropic:…, google:…, groq:…, mistral:…)",
                )
                judge_dd = gr.Dropdown(
                    label="Judge model",
                    choices=sorted({*local_models, defaults.judge}),
                    value=defaults.judge,
                    allow_custom_value=True,
                    info="A different judge mitigates the tribunal grading its own work",
                )
                files_panel = gr.Files(label="Workspace files", interactive=False)

        outputs = [chatbot, session_state, approval_group, approval_text, msg, files_panel]

        msg.submit(on_submit, [msg, chatbot, session_state, model_dd, judge_dd], outputs)
        approve_btn.click(on_approve, [chatbot, session_state], outputs)
        reject_btn.click(on_reject, [chatbot, session_state], outputs)

    return demo


if __name__ == "__main__":
    # Clear any containers and session workspaces a previous run left behind
    cleanup_stale_sandboxes(workspace_root=_WORKSPACE_ROOT)
    atexit.register(_shutdown)
    signal.signal(signal.SIGTERM, _handle_sigterm)
    build_ui().launch()

# Runs one graph turn on a worker thread and translates the stream into Qt
# signals. Same streaming approach as the Gradio prototype (app.py): the whole
# run stays on one thread so the session ContextVars hold for every node;
# events cross to the UI thread via the queued `event` signal.
#
# Event payloads ({"type": ...}):
#   sandbox_starting / session_ready {runtime, files}
#   tool_call {name, args, tribunal}       tool_result {name, content, tribunal}
#   tribunal_start {task}                  worker_output {text, tools}
#   critique {text}                        verdict {verdict}
#   tribunal_result {text}                 approval {tool, args, untrusted_from}
#   final {text, ctx_tokens}               stopped {}         error {text}

import threading

from PySide6.QtCore import QObject, Signal

from src.agent.graph import app
from src.agent.tools import DELEGATE_TOOL_NAME
from src.modules.abort import RunAborted

from .session import ChatSession


class GraphRunner(QObject):
    event = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.busy = False

    def run(self, session: ChatSession, graph_input) -> None:
        self.busy = True
        threading.Thread(target=self._work, args=(session, graph_input), daemon=True).start()

    def _emit(self, payload: dict) -> None:
        self.event.emit(payload)

    def _work(self, session: ChatSession, graph_input) -> None:
        try:
            if not session.started:
                self._emit({"type": "sandbox_starting"})
                session.ensure_started()
                self._emit({
                    "type": "session_ready",
                    "runtime": session.settings.runtime,
                    "files": len(session.files()),
                })
            with session.active():
                for namespace, update in app.stream(
                    graph_input,
                    config=session.config,
                    stream_mode="updates",
                    subgraphs=True,
                ):
                    for payload in self._translate(bool(namespace), update):
                        self._emit(payload)
            self._finish(session)
        except RunAborted:
            self._emit({"type": "stopped"})
        except Exception as exc:  # surfaced to the transcript, not a crash
            self._emit({"type": "error", "text": str(exc)})
        finally:
            self.busy = False

    def _finish(self, session: ChatSession) -> None:
        snapshot = app.get_state(session.config)
        for task in snapshot.tasks:
            for iv in task.interrupts:
                self._emit({"type": "approval", **iv.value})
                return
        messages = snapshot.values.get("messages", [])
        last = messages[-1] if messages else None
        if session.abort.is_set():
            self._emit({"type": "stopped"})
            return
        ctx = sum(len(str(getattr(m, "content", ""))) for m in messages) // 4
        text = str(getattr(last, "content", "")) if last is not None else ""
        self._emit({"type": "final", "text": text, "ctx_tokens": ctx})

    def _translate(self, tribunal: bool, update: dict) -> list[dict]:
        events: list[dict] = []
        for node, delta in update.items():
            if not isinstance(delta, dict):  # e.g. __interrupt__ payloads
                continue
            messages = delta.get("messages") or []
            if node in ("agent", "worker"):
                for message in messages:
                    for call in getattr(message, "tool_calls", None) or []:
                        if call["name"] == DELEGATE_TOOL_NAME:
                            events.append({"type": "tribunal_start", "task": call["args"].get("task", "")})
                        else:
                            events.append({"type": "tool_call", "name": call["name"],
                                           "args": call["args"], "tribunal": tribunal})
                if delta.get("worker_output"):
                    events.append({"type": "worker_output", "text": delta["worker_output"]})
            elif node == "governance":
                for message in messages:
                    events.append({"type": "tool_result", "name": message.name,
                                   "content": str(message.content), "tribunal": tribunal})
            elif node == "inspector" and delta.get("inspector_critique"):
                events.append({"type": "critique", "text": delta["inspector_critique"]})
            elif node == "judge" and delta.get("judge_verdict"):
                events.append({"type": "verdict", "verdict": delta["judge_verdict"]})
            elif node == "delegate":
                for message in messages:
                    events.append({"type": "tribunal_result", "text": str(message.content)})
        return events

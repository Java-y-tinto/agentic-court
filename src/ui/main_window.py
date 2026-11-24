# SentinelAI desktop shell: toolbar, chat list + per-chat workspace sidebar,
# streaming transcript, composer, status bar with Stop, log drawer, and the
# security dialogs. Layout and behavior follow docs/ui-mockup.html.

import logging
import shutil
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langgraph.types import Command
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QStackedWidget,
    QVBoxLayout, QWidget,
)

from src.agent.graph import app as agent_graph
from src.modules.logger import logger
from src.modules.memory import get_memory
from src.modules.models import display_name

from . import theme
from .chatview import ChatView, ToolChip
from .dialogs import (
    ApprovalDialog, EgressDialog, MemoryDialog, ModelsDialog, PolicyDialog,
    SettingsDialog, SkillsDialog,
)
from .runner import GraphRunner
from src.modules.web_search import SEARCH_WARN_THRESHOLD

from .session import ChatSession
from .settings import AppSettings
from .store import ChatStore


class _LogBridge(logging.Handler):
    """Forwards backend log records into the UI thread via a Qt signal."""

    def __init__(self, emit_fn):
        super().__init__(level=logging.INFO)
        self._emit = emit_fn

    def emit(self, record):
        cls = "warn" if record.levelno >= logging.WARNING else ""
        message = record.getMessage()
        if message.startswith("[Governance]"):
            cls = cls or "gov"
        self._emit(record.asctime if hasattr(record, "asctime") else "", cls, message)


class _Composer(QPlainTextEdit):
    """Chat input: Enter sends, Shift+Enter inserts a newline; grows with its
    content up to a few lines, then scrolls."""

    submitted = Signal()
    _MAX_LINES = 6

    def __init__(self):
        super().__init__()
        self.setProperty("cls", "composer-input")
        self.setTabChangesFocus(True)
        self.document().contentsChanged.connect(self._fit)
        self._fit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.insertPlainText("\n")
            else:
                self.submitted.emit()
            return
        super().keyPressEvent(event)

    def _fit(self):
        lines = min(max(self.document().blockCount(), 1), self._MAX_LINES)
        margins = self.contentsMargins()
        self.setFixedHeight(self.fontMetrics().lineSpacing() * lines
                            + int(self.document().documentMargin() * 2) + margins.top() + margins.bottom() + 6)


class _DropList(QListWidget):
    """Workspace file list that accepts host-file drops."""

    dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.dropped.emit(paths)


class MainWindow(QMainWindow):
    log_line = Signal(str, str, str)  # ts, cls, text

    def __init__(self, settings: AppSettings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle("SentinelAI")
        self.resize(1180, 780)

        self.sessions: list[ChatSession] = []
        self.views: dict[str, ChatView] = {}
        self.runner = GraphRunner(self)
        self.runner.event.connect(self._on_event)
        self._block = None            # assistant block of the turn in flight
        self._retry_button = None     # Retry under the latest answer
        self._editing = None          # session whose last prompt is being edited
        self._card = None             # tribunal card in flight
        self._chips: list[ToolChip] = []  # unfinished chips, FIFO per turn
        self._log_entries: list[tuple[str, str]] = []  # (cls, line)
        self._log_filter = "all"
        self._ctx_tokens = 0

        self._build_ui()
        self._refresh_send()

        self._log_handler = _LogBridge(lambda ts, cls, text: self.log_line.emit(ts, cls, text))
        self.log_line.connect(self._append_log)
        logger.addHandler(self._log_handler)

        self.store = ChatStore()
        for chat_id, title, created in self.store.chats():  # oldest first → newest ends on top
            self._restore_chat(chat_id, title, created)
        self.new_chat()

    # ── layout ────────────────────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(central)

        # toolbar
        toolbar = QWidget()
        toolbar.setProperty("cls", "toolbar")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(16, 8, 16, 8)
        brand = QLabel("SentinelAI")
        brand.setProperty("cls", "brand")
        bar.addWidget(brand)
        bar.addStretch()
        for label, slot in (("Models", self._open_models), ("Skills", self._open_skills),
                            ("Policy", self._open_policy), ("Settings", self._open_settings)):
            btn = QPushButton(label)
            btn.setProperty("cls", "flat")
            btn.clicked.connect(slot)
            bar.addWidget(btn)
        new_chat = QPushButton("+ New chat")
        new_chat.setProperty("cls", "newchat")
        new_chat.clicked.connect(self.new_chat)
        bar.addWidget(new_chat)
        root.addWidget(toolbar)

        # main split: sidebar | chat
        split = QSplitter()
        sidebar = QWidget()
        sidebar.setProperty("cls", "sidebar")
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(8, 10, 8, 8)
        chats_head = QLabel("Chats")
        chats_head.setProperty("cls", "sidehead")
        side.addWidget(chats_head)
        self.chat_list = QListWidget()
        self.chat_list.currentRowChanged.connect(self._switch_chat)
        self.chat_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.chat_list.customContextMenuRequested.connect(self._chat_menu)
        side.addWidget(self.chat_list, stretch=2)
        ws_head = QLabel("Workspace")
        ws_head.setProperty("cls", "sidehead")
        side.addWidget(ws_head)
        drop_hint = QLabel("Drop files below to share them with the agent")
        drop_hint.setProperty("cls", "meta")
        drop_hint.setWordWrap(True)
        side.addWidget(drop_hint)
        self.ws_list = _DropList()
        self.ws_list.dropped.connect(self._import_files)
        self.ws_list.itemDoubleClicked.connect(self._export_file)
        side.addWidget(self.ws_list, stretch=3)
        sidebar.setMinimumWidth(230)
        sidebar.setMaximumWidth(320)
        split.addWidget(sidebar)

        chat_col = QWidget()
        chat = QVBoxLayout(chat_col)
        chat.setContentsMargins(0, 0, 0, 0)
        chat.setSpacing(0)
        self.stack = QStackedWidget()
        chat.addWidget(self.stack, stretch=1)
        composer = QWidget()
        composer.setProperty("cls", "composer")
        comp = QHBoxLayout(composer)
        comp.setContentsMargins(16, 10, 16, 12)
        self.input = _Composer()
        self.input.setPlaceholderText("Type a message…  (\"delegate: …\" hands the task to the tribunal)")
        self.input.submitted.connect(self._send)
        comp.addWidget(self.input)
        self.cancel_edit_btn = QPushButton("Cancel edit")
        self.cancel_edit_btn.clicked.connect(self._cancel_edit)
        self.cancel_edit_btn.hide()
        comp.addWidget(self.cancel_edit_btn)
        self.send_btn = QPushButton("Send")
        self.send_btn.setProperty("cls", "primary")
        self.send_btn.clicked.connect(self._send)
        comp.addWidget(self.send_btn)
        chat.addWidget(composer)
        split.addWidget(chat_col)
        split.setStretchFactor(1, 1)
        root.addWidget(split, stretch=1)

        # status bar
        status = QWidget()
        status.setProperty("cls", "statusbar")
        st = QHBoxLayout(status)
        st.setContentsMargins(16, 4, 16, 4)
        self.st_sandbox = QLabel()
        st.addWidget(self.st_sandbox)
        self.st_searches = QLabel()
        self.st_searches.setProperty("cls", "muted")
        st.addWidget(self.st_searches)
        self.st_memory = QPushButton()
        self.st_memory.setProperty("cls", "flat")
        self.st_memory.clicked.connect(self._open_memory)
        st.addWidget(self.st_memory)
        self.st_egress = QPushButton()
        self.st_egress.setProperty("cls", "flat")
        self.st_egress.clicked.connect(self._open_egress)
        st.addWidget(self.st_egress)
        self.st_ctx = QLabel()
        self.st_ctx.setProperty("cls", "muted")
        st.addWidget(self.st_ctx)
        st.addStretch()
        self.st_working = QLabel()
        self.st_working.setProperty("cls", "warn")
        self.st_working.hide()
        st.addWidget(self.st_working)
        self.stop_btn = QPushButton("■ stop")
        self.stop_btn.setProperty("cls", "stop")
        self.stop_btn.clicked.connect(self._stop)
        self.stop_btn.hide()
        st.addWidget(self.stop_btn)
        self.log_toggle = QPushButton("log ▴")
        self.log_toggle.setProperty("cls", "flat")
        self.log_toggle.clicked.connect(self._toggle_log)
        st.addWidget(self.log_toggle)
        root.addWidget(status)

        # log drawer
        self.log_drawer = QWidget()
        drawer = QVBoxLayout(self.log_drawer)
        drawer.setContentsMargins(16, 6, 16, 6)
        controls = QHBoxLayout()
        self._filter_btns = {}
        for key, label in (("all", "all"), ("gov", "governance"), ("warn", "warnings")):
            btn = QPushButton(label)
            btn.setProperty("cls", "flat")
            btn.clicked.connect(partial(self._set_log_filter, key))
            self._filter_btns[key] = btn
            controls.addWidget(btn)
        controls.addStretch()
        copy = QPushButton("copy")
        copy.setProperty("cls", "flat")
        copy.clicked.connect(self._copy_log)
        controls.addWidget(copy)
        drawer.addLayout(controls)
        from PySide6.QtWidgets import QPlainTextEdit

        self.log_view = QPlainTextEdit()
        self.log_view.setProperty("cls", "log")
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(160)
        drawer.addWidget(self.log_view)
        self.log_drawer.hide()
        root.addWidget(self.log_drawer)

        self._work_timer = QTimer(self)
        self._work_timer.setInterval(100)
        self._work_timer.timeout.connect(self._tick_working)
        self._work_elapsed = 0.0
        self._work_label = "working…"
        self._spinner = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

        self._toast = QLabel(self)
        self._toast.setStyleSheet(
            f"background: {theme.PANEL3}; border: 1px solid {theme.BORDER};"
            "border-radius: 9px; padding: 10px 16px;")
        self._toast.setWordWrap(True)
        # overlay text must never swallow clicks on the widgets beneath it
        self._toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._toast.hide()

    # ── sessions & chat list ──────────────────────────────────────────

    @property
    def session(self) -> ChatSession | None:
        row = self.chat_list.currentRow()
        return self.sessions[row] if 0 <= row < len(self.sessions) else None

    def new_chat(self):
        if self.runner.busy:
            self.toast("Wait for the current run to finish")
            return
        # ponytail: reuse the blank draft instead of stacking "New chat" rows;
        # the title only changes once the user actually sends a message
        for row, existing in enumerate(self.sessions):
            if existing.title == "New chat":
                self.chat_list.setCurrentRow(row)
                return
        session = ChatSession(self.settings)
        view = ChatView()
        self.sessions.insert(0, session)
        self.views[session.id] = view
        self.stack.addWidget(view)
        item = QListWidgetItem(f"{session.title}\n{session.created}")
        self.chat_list.insertItem(0, item)
        self.chat_list.setCurrentRow(0)
        self._refresh_status()

    def _restore_chat(self, chat_id: str, title: str, created: str):
        session = ChatSession(self.settings, chat_id=chat_id, title=title, created=created)
        session.restored = self.store.messages(chat_id)
        view = ChatView()
        model = self.settings.selection().model
        for role, text in session.restored:
            if role == "user":
                view.add_user(text)
            else:
                view.add_assistant(model).add_para(text)
        self.sessions.insert(0, session)
        self.views[session.id] = view
        self.stack.addWidget(view)
        self.chat_list.insertItem(0, QListWidgetItem(f"{title}\n{created}"))

    def _switch_chat(self, row: int):
        if not (0 <= row < len(self.sessions)):
            return
        if self._editing is not None:
            self._cancel_edit()
        self.stack.setCurrentWidget(self.views[self.sessions[row].id])
        self._refresh_workspace()
        self._refresh_status()

    def _chat_menu(self, pos):
        row = self.chat_list.row(self.chat_list.itemAt(pos))
        if row < 0:
            return
        menu = QMenu(self)
        delete = menu.addAction("Delete chat")
        if menu.exec(self.chat_list.mapToGlobal(pos)) == delete:
            self._delete_chat(row)

    def _delete_chat(self, row: int):
        if self.runner.busy:
            self.toast("Wait for the current run to finish")
            return
        session = self.sessions[row]
        files = len(session.files())
        detail = f" and its {files} workspace file(s)" if files else ""
        if QMessageBox.question(
            self, "Delete chat", f"Delete “{session.title}”{detail}? This cannot be undone.",
        ) != QMessageBox.StandardButton.Yes:
            return
        # Mutate the model lists first: takeItem fires currentRowChanged and
        # _switch_chat must only see surviving sessions.
        self.sessions.pop(row)
        view = self.views.pop(session.id)
        self.chat_list.takeItem(row)
        self.stack.removeWidget(view)
        view.deleteLater()
        self.store.delete_chat(session.id)
        session.delete()
        logger.info("[UI] Deleted chat %s (%s)", session.title, session.id)
        if not self.sessions:
            self.new_chat()
        self._refresh_workspace()
        self._refresh_status()

    # ── send / run / events ───────────────────────────────────────────

    def _send(self):
        text = self.input.toPlainText().strip()
        session = self.session
        if not text or session is None or self.runner.busy or not self.settings.connections:
            return
        self.input.clear()
        if session.title == "New chat":
            session.title = text[:38] + ("…" if len(text) > 38 else "")
            self.chat_list.currentItem().setText(f"{session.title}\n{session.created}")
        self.store.upsert_chat(session.id, session.title, session.created)
        if self._editing is session and session.last_turn is not None:
            # Edited resend: replace the last turn instead of adding to it.
            self._cancel_edit(clear_input=False)
            before, prior, _old = session.last_turn
            rewind = self._discard_last_turn(session, drop_user=True)
        else:
            # First message after a restart: replay the stored transcript so the
            # agent regains the conversation (graph state died with the process).
            prior, session.restored = session.restored, []
            before = {m.id for m in agent_graph.get_state(session.config).values.get("messages", [])}
            rewind = []
        self.store.add_message(session.id, "user", text)
        self.views[session.id].add_user(text)
        session.last_turn = (before, prior, text)
        self._start_turn(session, rewind)

    def _discard_last_turn(self, session: ChatSession, drop_user: bool = False) -> list:
        """Remove the last answer (and, for an edit, the prompt) from the
        transcript and store; returns the RemoveMessages that rewind the graph
        state to before the turn, so nothing of it reaches the model's context."""
        view = self.views[session.id]
        # Long-term memory too: entries the discarded turn recorded (one run at a time,
        # so everything recorded since it began belongs to it).
        memory = get_memory()
        for entry in memory.entries():
            if entry.at >= session.turn_started:
                memory.delete(entry.kind, entry.id)
        self.store.drop_last(session.id, "assistant")
        if self._block is not None:
            self._block.setParent(None)
            self._block.deleteLater()
            self._block = None
        if drop_user:
            self.store.drop_last(session.id, "user")
            view.pop_user()
        before = session.last_turn[0]
        current = agent_graph.get_state(session.config).values.get("messages", [])
        return [RemoveMessage(m.id) for m in current if m.id not in before]

    def _retry(self):
        """Re-run the last prompt from the state as it was before it."""
        session = self.session
        if session is None or session.last_turn is None or self.runner.busy:
            return
        self._start_turn(session, self._discard_last_turn(session))

    def _edit(self):
        """Load the last prompt into the composer; sending it replaces that turn."""
        session = self.session
        if session is None or session.last_turn is None or self.runner.busy:
            return
        self._editing = session
        self.cancel_edit_btn.show()
        self.input.setPlainText(session.last_turn[2])
        self.input.setFocus()

    def _cancel_edit(self, clear_input: bool = True):
        self._editing = None
        self.cancel_edit_btn.hide()
        if clear_input:
            self.input.clear()

    def _delete_turn(self):
        """Remove the last prompt and its answer from the chat and the model's context."""
        session = self.session
        if session is None or session.last_turn is None or self.runner.busy:
            return
        self._cancel_edit()
        _before, prior, _text = session.last_turn
        rewind = self._discard_last_turn(session, drop_user=True)
        # History replayed with that turn (restored chat) belongs to earlier turns: put it back.
        history = [HumanMessage(t) if role == "user" else AIMessage(t) for role, t in prior]
        agent_graph.update_state(session.config, {"messages": [*rewind, *history]})
        session.last_turn = None
        self._retry_button = None
        self._refresh_status()

    def _start_turn(self, session: ChatSession, rewind: list):
        _before, prior, text = session.last_turn
        if self._retry_button is not None:
            self._retry_button.deleteLater()
            self._retry_button = None
        session.turn_started = datetime.now(timezone.utc).isoformat()
        view = self.views[session.id]
        view.clear_edit()
        view.show_typing()
        session.abort.clear()
        self._block = None
        self._card = None
        self._chips = []
        self._set_working(True, "agent is working…")
        messages = [HumanMessage(t) if role == "user" else AIMessage(t) for role, t in prior]
        self.runner.run(session, {"messages": [*rewind, *messages, HumanMessage(text)]})

    def _ensure_block(self):
        if self._block is None:
            model = self.settings.selection().model
            self._block = self.views[self.session.id].add_assistant(model)
        return self._block

    def _on_event(self, event: dict):
        kind = event["type"]
        session = self.session
        view = self.views[session.id] if session else None
        if kind == "sandbox_starting":
            self._set_working(True, "starting sandbox…")
        elif kind == "session_ready":
            view.add_sys(f"session started · sandbox up ({event['runtime']}) · "
                         f"{event['files']} file(s) in workspace")
            self._set_working(True, "agent is working…")
        elif kind == "tool_call":
            if event["tribunal"] and self._card is not None:
                self._card.add_trace(f"{event['name']}({event['args']})")
            else:
                self._chips.append(self._ensure_block().add_chip(event["name"], str(event["args"])))
        elif kind == "tool_result":
            self._finish_tool(event)
        elif kind == "tribunal_start":
            self._card = self._ensure_block().add_tribunal(event["task"])
            self._set_working(True, "tribunal is running…")
        elif kind == "worker_output":
            if self._card:
                self._card.set_worker_output(event["text"])
        elif kind == "critique":
            if self._card:
                self._card.set_critique(event["text"])
        elif kind == "verdict":
            if self._card:
                self._card.set_verdict(event["verdict"])
        elif kind == "tribunal_result":
            if self._card:
                selection = self.settings.selection()
                roles = " · ".join(f"{role}: {display_name(selection.for_role(role))}"
                                   for role in ("worker", "inspector", "judge"))
                self._card.finish(event["text"], roles)
                self._card = None
            self._set_working(True, "agent is working…")
        elif kind == "approval":
            self._handle_approval(event)
        elif kind == "final":
            self._ctx_tokens = event.get("ctx_tokens", 0)
            if event["text"]:
                self._ensure_block().add_para(event["text"])
                self.store.add_message(session.id, "assistant", event["text"])
                self._retry_button = self._block.add_retry(self._retry)
                view.set_edit(self._edit, self._delete_turn)
            view.hide_typing()
            self._set_working(False)
        elif kind == "stopped":
            for chip in self._chips:
                chip.set_status("⏹ stopped")
            self._chips = []
            view.hide_typing()
            view.add_sys("stopped by user · run terminated")
            self._set_working(False)
        elif kind == "error":
            block = self._ensure_block()
            block.add_para(f"Error during the run: {event['text']}")
            self._retry_button = block.add_retry(self._retry)
            view.set_edit(self._edit, self._delete_turn)
            view.hide_typing()
            self._set_working(False)
        self._refresh_status()
        self._refresh_workspace()

    def _finish_tool(self, event: dict):
        name, content = event["name"], event["content"]
        if event["tribunal"] and self._card is not None:
            first = content.splitlines()[0] if content else ""
            self._card.add_trace(f"→ {first[:120]}")
            return
        chip = next((c for c in self._chips if c.name == name), None)
        if chip is None:
            return
        self._chips.remove(chip)
        if content.startswith("Blocked by Governance"):
            status = "⛔ blocked"
        elif content == "Tool execution rejected by user":
            status = "✗ rejected"
        elif content.startswith("Not executed"):
            status = "⏹ stopped"
        elif chip._status == "awaiting approval":
            status = "✓ approved (session)" if name in (self.session.grants if self.session else set()) else "✓ approved"
        else:
            status = "✓ allowed"
        untrusted = name == "web_search" and status.startswith("✓")
        dest = "api.tavily.com" if name == "web_search" else ""
        chip.finish(status, chip.args_text, content, untrusted=untrusted, dest=dest)

    def _handle_approval(self, payload: dict):
        chip = next((c for c in self._chips if c.name == payload.get("tool")), None)
        if chip is not None:
            chip.set_status("awaiting approval")
        view = self.views[self.session.id]
        view.hide_typing()  # waiting on the user, not the model
        self._set_working(True, "waiting for approval…")
        dialog = ApprovalDialog(payload, self)
        dialog.exec()
        decision = dialog.decision
        logger.info("[Governance] User decision for %s: %s", payload.get("tool"), decision)
        view.show_typing()
        self._set_working(True, "agent is working…")
        self.runner.run(self.session, Command(resume=decision))

    def _stop(self):
        if self.session is not None:
            self.session.abort.set()
            self._set_working(True, "stopping…")

    # ── status bar / workspace / log ──────────────────────────────────

    def _refresh_send(self, busy: bool = False):
        connected = bool(self.settings.connections)
        self.send_btn.setEnabled(connected and not busy)
        self.send_btn.setToolTip("" if connected else "Add a model connection in Models first")

    def _set_working(self, on: bool, label: str = "working…"):
        self.input.setDisabled(on)
        self._refresh_send(busy=on)
        self.chat_list.setDisabled(on)  # a switch mid-run would misroute events
        self.st_working.setVisible(on)
        self.stop_btn.setVisible(on)
        self._work_label = label
        if on:
            if not self._work_timer.isActive():
                self._work_elapsed = 0.0
                self._work_timer.start()
            self.st_working.setText(label)
        else:
            self._work_timer.stop()
            self.input.setFocus()

    def _tick_working(self):
        self._work_elapsed += 0.1
        frame = self._spinner[int(self._work_elapsed * 10) % len(self._spinner)]
        self.st_working.setText(f"{frame} {self._work_label} ({self._work_elapsed:.0f}s)")

    def _refresh_status(self):
        session = self.session
        runtime = self.settings.runtime
        if runtime == "runc":
            self.st_sandbox.setText(f'<span style="color:{theme.AMBER}">⚠ runc · no kernel isolation</span>')
        else:
            self.st_sandbox.setText(f'<span style="color:{theme.GREEN}">🛡</span> sandbox · runsc')
        searches = session.web_search.count if session and session.web_search else 0
        if searches >= SEARCH_WARN_THRESHOLD:
            self.st_searches.setText(f'· <span style="color:{theme.AMBER}">searches {searches} ⚠</span>')
        else:
            self.st_searches.setText(f"· searches {searches}")
        self.st_memory.setText(f"memory {'on' if self.settings.memory_on else 'off'}")
        egress = len(session.web_search.egress) if session and session.web_search else 0
        taint = session.web_search.taint if session and session.web_search else ""
        self.st_egress.setText(f"⚠ egress {egress}" if taint else f"egress {egress}")
        self.st_egress.setToolTip(
            f"Untrusted external content entered this session via {taint}. "
            "Later requests may be steered by it." if taint else "Egress log")
        self.st_ctx.setText(f"· ctx {self._ctx_tokens / 1000:.1f}k/{self.settings.ctx_budget // 1000}k")

    def _refresh_workspace(self):
        session = self.session
        self.ws_list.clear()
        if session is None:
            return
        for path in session.files():
            size = path.stat().st_size
            label = f"{path.name}  ({size / 1024:.0f} KB)" if size < 1e6 else f"{path.name}  ({size / 1e6:.1f} MB)"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self.ws_list.addItem(item)

    def _import_files(self, paths: list[str]):
        session = self.session
        if session is None:
            return
        names = session.add_files(paths)
        if names:
            self.toast(f"{', '.join(names)} now visible to the agent at /workspace")
            logger.info("[Workspace] Received %s", ", ".join(names))
        self._refresh_workspace()

    def _export_file(self, item: QListWidgetItem):
        source = Path(item.data(Qt.ItemDataRole.UserRole))
        target, _ = QFileDialog.getSaveFileName(self, "Save to host", str(Path.home() / source.name))
        if target:
            shutil.copy(source, target)
            self.toast(f"{source.name} saved to {target}")
            logger.info("[Workspace] Exported %s to host", source.name)

    def _toggle_log(self):
        visible = not self.log_drawer.isVisible()
        self.log_drawer.setVisible(visible)
        self.log_toggle.setText("log ▾" if visible else "log ▴")

    def _set_log_filter(self, key: str):
        self._log_filter = key
        self.log_view.setPlainText("\n".join(
            line for cls, line in self._log_entries if key == "all" or cls == key))
        for k, btn in self._filter_btns.items():
            btn.setStyleSheet(f"color: {theme.ACCENT};" if k == key else "")

    def _append_log(self, _ts: str, cls: str, text: str):
        from datetime import datetime

        line = f"{datetime.now().strftime('%H:%M:%S')}  {text}"
        self._log_entries.append((cls, line))
        if self._log_filter == "all" or cls == self._log_filter:
            self.log_view.appendPlainText(line)

    def _copy_log(self):
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self.log_view.toPlainText())
        self.toast("Log copied to clipboard")

    def toast(self, text: str):
        self._toast.setText(text)
        self._toast.setMaximumWidth(max(200, self.width() - 36))
        self._toast.adjustSize()
        self._toast.move(max(18, self.width() - self._toast.width() - 18),
                         self.height() - self._toast.height() - 52)
        self._toast.show()
        self._toast.raise_()
        QTimer.singleShot(2600, self._toast.hide)

    # ── dialogs ───────────────────────────────────────────────────────

    def _open_models(self):
        ModelsDialog(self.settings, self).exec()
        self._refresh_send(busy=self.st_working.isVisible())

    def _open_skills(self):
        SkillsDialog(self.settings, self).exec()

    def _open_policy(self):
        PolicyDialog(self.settings, self).exec()

    def _open_settings(self):
        SettingsDialog(self.settings, self).exec()
        self._refresh_status()

    def _open_memory(self):
        MemoryDialog(self).exec()

    def _open_egress(self):
        session = self.session
        EgressDialog(session.web_search.egress if session and session.web_search else [], self).exec()

    # ── shutdown ──────────────────────────────────────────────────────

    def closeEvent(self, event):
        logger.removeHandler(self._log_handler)
        for session in self.sessions:
            session.stop()  # containers down, workspaces kept
        self.store.close()
        super().closeEvent(event)

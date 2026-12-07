# The app's dialogs. Approval is the security-critical one: focus lands on
# Reject, Enter never approves, Esc rejects — a reflexive double-Enter after
# sending a message must not execute an unreviewed command.

from datetime import date

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QCompleter, QDialog, QDialogButtonBox, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from src.modules.connections import BACKENDS, Connection, default_url, detect_models, model_spec
from src.modules.models import display_name
from src.modules.memory import get_memory
from src.modules.skill_info import inspect_skills
from src.tools.shell_security import BLOCKED_SHELL_PATTERNS

from . import theme
from .settings import HOST_WEB_SEARCH, AppSettings


def _h2(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("cls", "h2")
    return label


def _section(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setProperty("cls", "setsec")
    return label


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("cls", "meta")
    label.setWordWrap(True)
    return label


def _code(text: str, height: int = 0) -> QPlainTextEdit:
    box = QPlainTextEdit(text)
    box.setProperty("cls", "code")
    box.setReadOnly(True)
    if height:
        box.setFixedHeight(height)
    return box


def _clear(layout) -> None:
    """Empty a layout before a re-render, nested layouts included: a sub-layout's
    widgets belong to the parent widget, so takeAt alone leaves them on screen."""
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            _clear(item.layout())


def _scroll_body(dialog: QDialog) -> QVBoxLayout:
    """Standard modal skeleton: a scrollable body the caller fills."""
    outer = QVBoxLayout(dialog)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    inner = QWidget()
    body = QVBoxLayout(inner)
    body.setSpacing(10)
    scroll.setWidget(inner)
    outer.addWidget(scroll)
    close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    close.rejected.connect(dialog.reject)
    close.clicked.connect(lambda _: dialog.reject())
    outer.addWidget(close)
    return body


# ── Approval ──────────────────────────────────────────────────────────


class ApprovalDialog(QDialog):
    def __init__(self, payload: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Approval required")
        self.setMinimumWidth(520)
        self.decision = "no"  # Esc / close = reject, the safe default

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(_h2("Approval required"))

        tool = payload.get("tool", "?")
        where = "host" if tool in ("web_search", "load_image") else "sandbox"
        color, dim = (theme.HOST, theme.HOST_DIM) if where == "host" else (theme.ACCENT, theme.ACCENT_DIM)
        line = QLabel(f'Tool&nbsp;&nbsp;<b style="font-family:{theme.MONO}">{tool}</b>&nbsp; '
                      + theme.badge(where, color, dim))
        line.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(line)

        reason = QLabel("Policy verdict: REQUIRE_APPROVAL. Review the arguments before this executes.")
        reason.setProperty("cls", "warn")
        reason.setWordWrap(True)
        layout.addWidget(reason)

        if payload.get("untrusted_from"):
            prov = QLabel(f"⚠ Requested after processing untrusted content from {payload['untrusted_from']}.")
            prov.setProperty("cls", "warn")
            prov.setWordWrap(True)
            layout.addWidget(prov)

        layout.addWidget(_code(str(payload.get("args", "")), height=140))

        buttons = QHBoxLayout()
        buttons.addStretch()
        reject = QPushButton("Reject (Esc)")
        reject.setProperty("cls", "danger")
        once = QPushButton("Approve once")
        session = QPushButton("Approve for session")
        for btn, decision in ((reject, "no"), (once, "once"), (session, "session")):
            btn.setAutoDefault(False)
            btn.setDefault(False)
            btn.clicked.connect(lambda _=False, d=decision: self._decide(d))
            buttons.addWidget(btn)
        layout.addLayout(buttons)
        reject.setFocus()

    def _decide(self, decision: str):
        self.decision = decision
        self.accept()

    def keyPressEvent(self, event):  # no Enter-to-approve, ever
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return
        super().keyPressEvent(event)


# ── Models (connections) ──────────────────────────────────────────────


_catalogs: dict[str, list[str]] = {}  # url -> model ids, once per app run


class ModelsDialog(QDialog):
    changed = Signal()

    def __init__(self, settings: AppSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Models")
        self.setMinimumSize(620, 520)
        self.settings = settings
        self.body = _scroll_body(self)
        self._render()

    def _render(self):
        _clear(self.body)

        self.body.addWidget(_h2("Models"))
        self.body.addWidget(_section("Connections"))
        if not self.settings.connections:
            self.body.addWidget(_hint("No connections. Add the local Ollama below."))
        for i, conn in enumerate(self.settings.connections):
            card = QFrame()
            card.setProperty("cls", "card")
            lay = QVBoxLayout(card)
            top = QHBoxLayout()
            top.addWidget(QLabel(f"<b>{BACKENDS[conn.backend].label}</b>"))
            url = QLabel(conn.url)
            url.setProperty("cls", "meta")
            top.addWidget(url)
            top.addStretch()
            top.addWidget(QLabel(f'<span style="color:{theme.GREEN}">✓ {len(conn.models)} model(s)</span>'))
            remove = QPushButton("×")
            remove.setProperty("cls", "danger")
            remove.setFixedWidth(32)
            remove.clicked.connect(lambda _=False, idx=i: self._remove(idx))
            top.addWidget(remove)
            lay.addLayout(top)
            models = QLabel(" · ".join(conn.models) or "no models detected")
            models.setProperty("cls", "muted")
            models.setWordWrap(True)
            lay.addWidget(models)
            self.body.addWidget(card)

        self.body.addWidget(_section("Add connection"))
        form = QFormLayout()
        self.backend = QComboBox()
        for key, backend in BACKENDS.items():
            self.backend.addItem(backend.label, key)
        self.url = QLineEdit()
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("sk-…")
        self.model_name = QComboBox()
        self.model_name.setEditable(True)
        self.model_name.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model_name.lineEdit().setPlaceholderText("type to search, e.g. deepseek")
        completer = self.model_name.completer()
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._catalog: list[str] = []
        form.addRow("Backend", self.backend)
        form.addRow("URL", self.url)
        self._key_label = QLabel("API key")
        self._model_label = QLabel("Model id")
        form.addRow(self._key_label, self.key)
        form.addRow(self._model_label, self.model_name)
        self.backend.currentIndexChanged.connect(self._sync_form)
        self._sync_form()
        self.body.addLayout(form)

        add = QPushButton("Test && add")
        add.setProperty("cls", "primary")
        add.clicked.connect(self._add)
        self.body.addWidget(add, alignment=Qt.AlignmentFlag.AlignRight)
        self.body.addWidget(_hint(
            "Local backends (Ollama, llama.cpp, KoboldCpp) need no key; models are "
            "discovered from the server. API backends need a key; for OpenRouter, "
            "search its catalog and add models one at a time. Non-Ollama backends require the openai "
            "extra: uv sync --extra openai."))
        self.body.addStretch()

    def _sync_form(self):
        key = self.backend.currentData()
        backend = BACKENDS[key]
        self.url.setText(default_url(key))
        for w in (self._key_label, self.key):
            w.setVisible(backend.needs_key)
        for w in (self._model_label, self.model_name):
            w.setVisible(backend.needs_model_name)
        self._catalog = []
        self.model_name.clear()
        if backend.needs_model_name:
            url = self.url.text().strip()
            if url not in _catalogs:
                # ponytail: synchronous fetch, same trade-off as _add's probe below.
                try:
                    _catalogs[url] = detect_models(key, url)
                except Exception:
                    pass  # offline: the field stays free-text, _add's check is skipped
            self._catalog = _catalogs.get(url, [])
            self.model_name.addItems(self._catalog)
            self.model_name.setCurrentIndex(-1)

    def _remove(self, index: int):
        self.settings.connections.pop(index)
        self.settings.save()
        self.changed.emit()
        self._render()

    def _add(self):
        backend = self.backend.currentData()
        url = self.url.text().strip()
        if not url:
            return
        # ponytail: synchronous probe with a 6s timeout — a frozen dialog beats
        # a thread for a local endpoint check; move off-thread if remote adds lag.
        try:
            if BACKENDS[backend].needs_model_name:
                model = self.model_name.currentText().strip()
                if not model or (self._catalog and model not in self._catalog):
                    self.model_name.setFocus()
                    if model:
                        QMessageBox.warning(self, "Unknown model", f"{model!r} is not in the {url} catalog.")
                    return
                models = [model]
            else:
                models = detect_models(backend, url, self.key.text().strip())
        except Exception as exc:
            QMessageBox.warning(self, "Connection failed", f"Could not reach {url}:\n{exc}")
            return
        api_key = self.key.text().strip()
        existing = next((c for c in self.settings.connections
                         if (c.backend, c.url, c.api_key) == (backend, url, api_key)), None)
        if existing:
            existing.models = sorted(set(existing.models) | set(models))
        else:
            self.settings.connections.append(Connection(backend=backend, url=url, api_key=api_key, models=models))
        self.settings.save()
        self.changed.emit()
        self._render()


def role_choices(settings: AppSettings) -> list[tuple[str, str]]:
    """(label, spec) options for the role dropdowns, from every connection."""
    choices = []
    for conn in settings.connections:
        for model in conn.models:
            choices.append((f"{model} · {BACKENDS[conn.backend].label}", model_spec(conn, model)))
    return choices


# ── Settings ──────────────────────────────────────────────────────────


class SettingsDialog(QDialog):
    def __init__(self, settings: AppSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumSize(620, 560)
        self.settings = settings

        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        body = QVBoxLayout(inner)
        body.setSpacing(10)
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        body.addWidget(_h2("Settings"))
        body.addWidget(_hint("Applied at next session start (a new chat)."))

        body.addWidget(_section("Models per role"))
        grid = QFormLayout()
        self.role_boxes: dict[str, QComboBox] = {}
        for role in ("agent", "worker", "inspector", "judge"):
            box = QComboBox()
            box.setEditable(True)  # custom provider:model specs can be typed
            box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            box.completer().setFilterMode(Qt.MatchFlag.MatchContains)
            self.role_boxes[role] = box
            grid.addRow(role.capitalize(), box)
        self._fill_roles({role: self.settings.roles.get(role, "") for role in self.role_boxes})
        body.addLayout(grid)
        manage = QPushButton("Manage models…")
        manage.clicked.connect(self._open_models)
        row = QHBoxLayout()
        row.addWidget(_hint("Type to search. Choices come from your connections."))
        row.addWidget(manage)
        body.addLayout(row)

        body.addWidget(_section("Limits"))
        limits = QFormLayout()
        self.max_iter = QSpinBox(); self.max_iter.setRange(1, 10); self.max_iter.setValue(settings.max_iterations)
        self.max_rounds = QSpinBox(); self.max_rounds.setRange(1, 50); self.max_rounds.setValue(settings.max_tool_rounds)
        self.max_searches = QSpinBox(); self.max_searches.setRange(0, 1000); self.max_searches.setValue(settings.max_web_searches)
        self.max_searches.setSpecialValueText("unlimited")  # shown for 0
        self.ctx_budget = QSpinBox(); self.ctx_budget.setRange(1000, 200000); self.ctx_budget.setValue(settings.ctx_budget)
        self.memory = QComboBox(); self.memory.addItems(["on", "off"])
        self.memory.setCurrentText("on" if settings.memory_on else "off")
        self.runtime = QComboBox()
        self.runtime.addItem("runsc (gVisor)", "runsc")
        self.runtime.addItem("runc (dev only, no kernel isolation)", "runc")
        self.runtime.setCurrentIndex(0 if settings.runtime == "runsc" else 1)
        self.runtime.currentIndexChanged.connect(self._confirm_runtime)
        limits.addRow("Max tribunal iterations", self.max_iter)
        limits.addRow("Max tool rounds / cycle", self.max_rounds)
        limits.addRow("Max web searches / session", self.max_searches)
        limits.addRow("Context budget (tokens)", self.ctx_budget)
        limits.addRow("Long-term memory", self.memory)
        limits.addRow("Sandbox runtime", self.runtime)
        body.addLayout(limits)

        body.addWidget(_section("Skill environment variables"))
        body.addWidget(_hint("Injected into that skill's server process at session start; masked once "
                             "saved. The web_search entry is host-side (e.g. TAVILY_API_KEY)."))
        self.env_rows = QVBoxLayout()
        body.addLayout(self.env_rows)
        add_row = QHBoxLayout()
        self.env_skill = QComboBox()
        self.env_skill.addItem(HOST_WEB_SEARCH)
        skills, _ = inspect_skills()
        for info in skills:
            self.env_skill.addItem(info.file)
        self.env_key = QLineEdit(); self.env_key.setPlaceholderText("KEY")
        self.env_val = QLineEdit(); self.env_val.setPlaceholderText("value")
        env_add = QPushButton("Add")
        env_add.clicked.connect(self._add_env)
        for w in (self.env_skill, self.env_key, self.env_val, env_add):
            add_row.addWidget(w)
        body.addLayout(add_row)
        self._render_env()
        body.addStretch()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def _confirm_runtime(self):
        if self.runtime.currentData() == "runc":
            answer = QMessageBox.warning(
                self, "Disable kernel isolation?",
                "runc disables gVisor kernel-level isolation (dev only). Continue without it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                self.runtime.setCurrentIndex(0)

    def _render_env(self):
        _clear(self.env_rows)
        for skill, env in self.settings.skill_env.items():
            for key in env:
                row = QWidget()
                lay = QHBoxLayout(row)
                lay.setContentsMargins(0, 0, 0, 0)
                skill_label = QLabel(skill)
                skill_label.setProperty("cls", "meta")
                skill_label.setFixedWidth(180)
                lay.addWidget(skill_label)
                lay.addWidget(QLabel(key))
                lay.addStretch()
                lay.addWidget(QLabel("••••••••"))
                remove = QPushButton("×")
                remove.setProperty("cls", "danger")
                remove.setFixedWidth(32)
                remove.clicked.connect(lambda _=False, s=skill, k=key: self._del_env(s, k))
                lay.addWidget(remove)
                self.env_rows.addWidget(row)

    def _add_env(self):
        key = self.env_key.text().strip()
        if not key:
            self.env_key.setFocus()
            return
        self.settings.skill_env.setdefault(self.env_skill.currentText(), {})[key] = self.env_val.text()
        self.env_key.clear()
        self.env_val.clear()
        self._render_env()

    def _del_env(self, skill: str, key: str):
        self.settings.skill_env.get(skill, {}).pop(key, None)
        self._render_env()

    def _role_spec(self, box: QComboBox) -> str:
        """The chosen item's spec, or the typed text if it matches no item."""
        data = box.currentData() if box.currentText() == box.itemText(box.currentIndex()) else None
        return data if data is not None else box.currentText().strip()

    def _fill_roles(self, current: dict[str, str]) -> None:
        choices = role_choices(self.settings)
        for role, box in self.role_boxes.items():
            box.clear()
            box.addItem("env default (MODEL)" if role == "agent" else "same as agent", "")
            for label, spec in choices:
                box.addItem(label, spec)
            spec = current.get(role, "")
            if spec and box.findData(spec) < 0:  # a typed spec or a removed connection's model
                box.addItem(f"{display_name(spec)} · custom", spec)
            box.setCurrentIndex(box.findData(spec))

    def _open_models(self):
        current = {role: self._role_spec(box) for role, box in self.role_boxes.items()}
        models = ModelsDialog(self.settings, self)
        models.changed.connect(lambda: self._fill_roles(current))
        models.exec()

    def _save(self):
        for role, box in self.role_boxes.items():
            self.settings.roles[role] = self._role_spec(box)
        self.settings.max_iterations = self.max_iter.value()
        self.settings.max_tool_rounds = self.max_rounds.value()
        self.settings.max_web_searches = self.max_searches.value()
        self.settings.ctx_budget = self.ctx_budget.value()
        self.settings.memory_on = self.memory.currentText() == "on"
        self.settings.runtime = self.runtime.currentData()
        self.settings.save()
        self.settings.apply()  # get_memory re-reads MEMORY per call, so the toggle is live
        self.accept()


# ── Skills ────────────────────────────────────────────────────────────


class SkillsDialog(QDialog):
    def __init__(self, settings: AppSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Skills")
        self.setMinimumSize(680, 560)
        self.body = _scroll_body(self)
        self._render()

    def _render(self):
        _clear(self.body)
        skills, ignored = inspect_skills()
        self.body.addWidget(_h2("Skills"))
        self.body.addWidget(_hint(f"{len(skills)} recognized · src/MCP/skills/ · mounted read-only in "
                                  "the sandbox, so the agent cannot modify them; external modification "
                                  "is caught by the content hash."))
        for info in skills:
            card = QFrame()
            card.setProperty("cls", "card")
            lay = QVBoxLayout(card)
            top = QHBoxLayout()
            name = QLabel(f'<span style="font-family:{theme.MONO}; font-weight:600">{info.file}</span> '
                          + theme.badge(info.group_label, theme.MUTED, theme.PANEL3))
            top.addWidget(name)
            top.addStretch()

            review = self.settings.skill_reviews.get(info.file)
            changed = review is not None and review.get("sha256") != info.sha256
            if review is None:
                state = QLabel(f'<span style="color:{theme.AMBER}">⚠ never reviewed</span>')
            elif changed:
                state = QLabel(f'<span style="color:{theme.AMBER}">⚠ code changed since your review '
                               f'({review.get("date", "?")})</span>')
            else:
                state = QLabel(f'<span style="color:{theme.GREEN}">✓ reviewed by you · {review.get("date", "?")}</span>')
            top.addWidget(state)
            if review is None or changed:
                mark = QPushButton("mark reviewed")
                mark.setProperty("cls", "link")
                mark.clicked.connect(lambda _=False, f=info.file, h=info.sha256: self._mark(f, h))
                top.addWidget(mark)
            lay.addLayout(top)

            tools = QLabel(" ".join(
                theme.badge(t, theme.ACCENT, theme.ACCENT_DIM) for t in info.tools) or "no tools found")
            tools.setTextFormat(Qt.TextFormat.RichText)
            lay.addWidget(tools)
            for key, value in (
                ("capabilities", info.capabilities),
                ("deps", info.resolved_deps or info.group_label + " (env not built yet)"),
                ("sha256", f"{info.sha256[:6]}…{info.sha256[-4:]} · scan: {info.scan}"),
                ("shares env with", ", ".join(info.shared_with) or "nothing (own env + server)"),
            ):
                line = QLabel(f'<span style="color:{theme.FAINT}; font-size:11px; font-weight:700">'
                              f'{key.upper()}</span>  <span style="color:{theme.MUTED}">{value}</span>')
                line.setWordWrap(True)
                lay.addWidget(line)

            source = _code(info.source, height=240)
            source.setVisible(False)
            toggle = QPushButton("view source")
            toggle.setProperty("cls", "link")
            toggle.clicked.connect(lambda _=False, s=source, b=toggle: (
                s.setVisible(not s.isVisible()),
                b.setText("hide source" if s.isVisible() else "view source")))
            lay.addWidget(toggle, alignment=Qt.AlignmentFlag.AlignLeft)
            lay.addWidget(source)
            self.body.addWidget(card)

        if ignored:
            self.body.addWidget(_hint(
                f"Ignored: {', '.join(ignored)} (no PEP 723 header or no register(mcp)). Drop a valid "
                "skill file into src/MCP/skills/; it is picked up at the next session start."))
        self.body.addStretch()

    def _mark(self, file: str, sha256: str):
        self.settings.skill_reviews[file] = {"sha256": sha256, "date": date.today().isoformat()}
        self.settings.save()
        self._render()


# ── Policy ────────────────────────────────────────────────────────────


class PolicyDialog(QDialog):
    _NOTES = {
        "run_shell": "+ blocklist rules below",
        "web_search": "logged · search-only",
        "load_image": "reads only /workspace",
    }

    def __init__(self, settings: AppSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Policy")
        self.setMinimumSize(620, 520)
        body = _scroll_body(self)
        body.addWidget(_h2("Policy"))
        body.addWidget(_hint("Evaluation: rules first, then the tool default. Sandboxed tools "
                             "auto-allow because the sandbox itself is the control; host-side tools "
                             "are bounded by their own hard limits."))
        body.addWidget(_section("Tool defaults"))

        skills, _ = inspect_skills()
        tools = [(t, "sandbox") for info in skills for t in info.tools]
        tools += [("web_search", "host"), ("load_image", "host")]
        grid = QGridLayout()
        from src.tools.policy import set_tool_default, tool_default

        for row, (tool, where) in enumerate(tools):
            name = QLabel(f'<span style="font-family:{theme.MONO}">{tool}</span>')
            grid.addWidget(name, row, 0)
            color, dim = (theme.HOST, theme.HOST_DIM) if where == "host" else (theme.ACCENT, theme.ACCENT_DIM)
            badge = QLabel(theme.badge(where, color, dim))
            grid.addWidget(badge, row, 1)
            note = QLabel(self._NOTES.get(tool, ""))
            note.setProperty("cls", "meta")
            grid.addWidget(note, row, 2)
            sel = QComboBox()
            sel.addItems(["allow", "ask", "deny"])
            sel.setCurrentText(tool_default(tool))
            sel.currentTextChanged.connect(
                lambda level, t=tool: (set_tool_default(t, level),
                                       self.settings.policy_overrides.__setitem__(t, level),
                                       self.settings.save()))
            grid.addWidget(sel, row, 3)
        body.addLayout(grid)

        body.addWidget(_section("Rules"))
        for _pattern, reason in BLOCKED_SHELL_PATTERNS:
            body.addWidget(QLabel(
                f'<span style="font-family:{theme.MONO}">run_shell</span> '
                f'<span style="color:{theme.MUTED}">· {reason}</span> '
                + theme.badge("DENY", theme.RED, theme.RED_DIM)))
        body.addWidget(QLabel(
            f'<span style="font-family:{theme.MONO}">*</span> '
            f'<span style="color:{theme.MUTED}">· unknown tool name (fabricated capability)</span> '
            + theme.badge("DENY", theme.RED, theme.RED_DIM)))
        body.addStretch()


# ── Memory ────────────────────────────────────────────────────────────


class MemoryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Memory")
        self.setMinimumSize(620, 480)
        self.body = _scroll_body(self)
        self._render()

    def _render(self):
        _clear(self.body)
        self.body.addWidget(_h2("Memory"))
        self.body.addWidget(_hint("Long-term, shared across sessions. Recalled entries re-enter "
                                  "prompts labeled as untrusted reference data. Deleting an entry "
                                  "removes it from all future sessions."))
        entries = get_memory().entries()
        if not entries:
            self.body.addWidget(_hint("Memory is empty."))
        for entry in entries:
            card = QFrame()
            card.setProperty("cls", "card")
            lay = QVBoxLayout(card)
            top = QHBoxLayout()
            color, dim = ((theme.GREEN, theme.GREEN_DIM) if entry.kind == "solution"
                          else (theme.AMBER, theme.AMBER_DIM))
            kind = QLabel(theme.badge(entry.kind.upper(), color, dim))
            top.addWidget(kind)
            task = QLabel(f"<b>{entry.task[:80]}</b>")
            task.setWordWrap(True)
            top.addWidget(task, stretch=1)
            remove = QPushButton("×")
            remove.setProperty("cls", "danger")
            remove.setFixedWidth(32)
            remove.clicked.connect(lambda _=False, e=entry: self._delete(e))
            top.addWidget(remove)
            lay.addLayout(top)
            payload = QLabel(entry.payload[:300])
            payload.setProperty("cls", "muted")
            payload.setWordWrap(True)
            lay.addWidget(payload)
            source = "tribunal (vetted)" if entry.source == "tribunal" else "agent (unvetted)"
            lay.addWidget(_hint(f"source: {source} · {entry.at[:19]}"))
            self.body.addWidget(card)
        self.body.addStretch()

    def _delete(self, entry):
        get_memory().delete(entry.kind, entry.id)
        self._render()


# ── Egress ────────────────────────────────────────────────────────────


class EgressDialog(QDialog):
    def __init__(self, egress: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Egress")
        self.setMinimumSize(560, 400)
        body = _scroll_body(self)
        body.addWidget(_h2("Egress"))
        body.addWidget(_hint("Everything that left the machine this session. Only web_search crosses "
                             "the network boundary: host-side, search-only, logged. "
                             "The sandbox has no network access."))
        if not egress:
            body.addWidget(_hint("Nothing has left the machine this session."))
        for event in reversed(egress):
            line = QLabel(
                f'<span style="font-family:{theme.MONO}; color:{theme.FAINT}">{event.at}</span>  '
                f'<span style="font-family:{theme.MONO}">{event.tool}</span>  '
                f'<b style="color:{theme.HOST}">{event.dest}</b> '
                f'<span style="color:{theme.MUTED}">· {event.what}</span>')
            line.setWordWrap(True)
            body.addWidget(line)
        body.addStretch()

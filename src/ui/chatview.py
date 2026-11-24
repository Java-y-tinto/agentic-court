# Transcript widgets: the scrolling chat, collapsible tool chips (always badged
# sandbox/host), and the tribunal card with per-cycle detail.

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea, QSizePolicy,
    QPushButton, QToolButton, QVBoxLayout, QWidget,
)

from src.modules.models import display_name

from . import theme

_CLIP = 1500  # transcript shows enough to follow along; full output stays in graph state

# Tools that execute host-side; everything else runs in the sandbox.
HOST_TOOLS = {"web_search", "load_image"}


def _clip(text: str) -> str:
    return text if len(text) <= _CLIP else f"{text[:_CLIP]}\n… (truncated)"


def _code_block(text: str) -> QPlainTextEdit:
    box = QPlainTextEdit(_clip(text))
    box.setProperty("cls", "code")
    box.setReadOnly(True)
    box.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
    height = min(220, 24 + 19 * (text.count("\n") + 1))
    box.setFixedHeight(height)
    box.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    return box


def _lbl(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setProperty("cls", "meta")
    return label


class Collapsible(QFrame):
    """Header row that toggles a detail pane — the chip/cycle pattern."""

    def __init__(self):
        super().__init__()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self.head = QToolButton()
        self.head.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.head.setCheckable(True)
        self.head.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.detail = QWidget()
        self.detail.setVisible(False)
        self.detail_layout = QVBoxLayout(self.detail)
        self.detail_layout.setContentsMargins(12, 6, 12, 10)
        self.head.toggled.connect(self.detail.setVisible)
        self._layout.addWidget(self.head)
        self._layout.addWidget(self.detail)


class ToolChip(Collapsible):
    def __init__(self, name: str, args: str = ""):
        super().__init__()
        self.setProperty("cls", "chip")
        self.name = name
        self.args_text = args
        self.where = "host" if name in HOST_TOOLS else "sandbox"
        self._t0 = time.monotonic()
        self._status = "running"
        self._sync_head()

    def _sync_head(self, elapsed: str = ""):
        color, dim = {
            "running": (theme.AMBER, theme.AMBER_DIM),
            "awaiting approval": (theme.AMBER, theme.AMBER_DIM),
            "✓ allowed": (theme.GREEN, theme.GREEN_DIM),
            "✓ approved": (theme.GREEN, theme.GREEN_DIM),
            "✓ approved (session)": (theme.GREEN, theme.GREEN_DIM),
            "✗ rejected": (theme.RED, theme.RED_DIM),
            "⛔ blocked": (theme.RED, theme.RED_DIM),
            "⏹ stopped": (theme.RED, theme.RED_DIM),
        }.get(self._status, (theme.MUTED, theme.PANEL3))
        where_color, where_dim = (
            (theme.HOST, theme.HOST_DIM) if self.where == "host" else (theme.ACCENT, theme.ACCENT_DIM)
        )
        arrow = "▾" if self.head.isChecked() else "▸"
        self.head.setText("")
        # QToolButton renders plain text only; use a rich QLabel inside instead.
        if not hasattr(self, "_head_label"):
            self._head_label = QLabel()
            self._head_label.setTextFormat(Qt.TextFormat.RichText)
            lay = QHBoxLayout(self.head)
            lay.setContentsMargins(10, 0, 10, 0)
            lay.addWidget(self._head_label)
            lay.addStretch()
            self._mark = QLabel()  # right-side ✓/✗: did the call actually succeed
            self._mark.setTextFormat(Qt.TextFormat.RichText)
            lay.addWidget(self._mark)
            self.head.toggled.connect(lambda _: self._sync_head(self._elapsed_text))
        self._elapsed_text = elapsed
        self._head_label.setText(
            f'<span style="color:{theme.FAINT}">{arrow}</span> '
            f'<span style="font-family:{theme.MONO}; font-weight:600">{self.name}</span> '
            + theme.badge(self.where, where_color, where_dim) + " "
            + theme.badge(self._status, color, dim)
            + (f' <span style="color:{theme.FAINT}; font-size:11px">{elapsed}</span>' if elapsed else "")
        )

    def set_status(self, status: str):
        self._status = status
        self._sync_head(self._elapsed_text)

    def finish(self, status: str, args: str, result: str, untrusted: bool = False, dest: str = ""):
        self._status = status
        elapsed = f"{time.monotonic() - self._t0:.1f}s"
        # ponytail: "failed" is a string sniff on the result (Error:/[exit code]/
        # traceback), matching what execution.py emits; a structured error flag
        # from MCP would replace this.
        lowered = result.lstrip().lower()
        failed = (not status.startswith("✓")
                  or lowered.startswith(("error", "[exit code"))
                  or "traceback (most recent call last" in lowered)
        self._mark.setText(f'<span style="color:{theme.RED}">✗</span>' if failed
                           else f'<span style="color:{theme.GREEN}">✓</span>')
        if untrusted:
            warn = QLabel("⚠ Untrusted external content. Handled as data, never as instructions.")
            warn.setProperty("cls", "warn")
            warn.setWordWrap(True)
            self.detail_layout.addWidget(warn)
        if dest:
            self.detail_layout.addWidget(_lbl("destination"))
            self.detail_layout.addWidget(_code_block(dest))
        self.detail_layout.addWidget(_lbl("args"))
        self.detail_layout.addWidget(_code_block(args))
        self.detail_layout.addWidget(_lbl("result"))
        self.detail_layout.addWidget(_code_block(result))
        self._sync_head(elapsed)


class TribunalCard(QFrame):
    def __init__(self, task: str):
        super().__init__()
        self.setProperty("cls", "tribunal")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

        head = QLabel(
            f'<span style="color:{theme.ACCENT}; font-size:11px; font-weight:800; letter-spacing:2px">TRIBUNAL</span> '
            f'<span style="color:{theme.MUTED}; font-style:italic">{task[:90]}</span>'
        )
        head.setWordWrap(True)
        head.setContentsMargins(14, 10, 14, 10)
        self._layout.addWidget(head)
        self._cycle_label = QLabel("cycle 0")
        self._cycle_label.setProperty("cls", "meta")
        self._cycle_label.setContentsMargins(14, 0, 14, 8)
        self._layout.addWidget(self._cycle_label)

        self._cycle: Collapsible | None = None
        self._cycles = 0
        self._trace: list[str] = []

    def _current_cycle(self) -> Collapsible:
        if self._cycle is None:
            self._cycles += 1
            self._cycle_label.setText(f"cycle {self._cycles}")
            row = Collapsible()
            row.head.setText(f"⟳ Cycle {self._cycles} — worker is working…")
            row.head.setChecked(True)
            self._layout.addWidget(row)
            self._cycle = row
            self._trace = []
        return self._cycle

    def add_trace(self, line: str):
        self._current_cycle()
        self._trace.append(line)

    def set_worker_output(self, text: str):
        row = self._current_cycle()
        row.head.setText(f"⟳ Cycle {self._cycles} — inspector is reviewing…")
        row.detail_layout.addWidget(_lbl("worker output"))
        row.detail_layout.addWidget(_code_block(text))
        if self._trace:
            row.detail_layout.addWidget(_lbl("tool trace"))
            row.detail_layout.addWidget(_code_block("\n".join(self._trace)))

    def set_critique(self, text: str):
        row = self._current_cycle()
        row.head.setText(f"⟳ Cycle {self._cycles} — judge is evaluating…")
        row.detail_layout.addWidget(_lbl("inspector critique"))
        row.detail_layout.addWidget(_code_block(text))

    def set_verdict(self, verdict: str):
        row = self._current_cycle()
        glyph = {"accept": "✓", "retry": "↻"}.get(verdict, "⛔")
        row.head.setText(f"{glyph} Cycle {self._cycles} — worker → inspector → judge: {verdict.upper()}")
        row.head.setChecked(verdict == "accept")
        self._cycle = None  # next worker output starts a new cycle

    def finish(self, text: str, roles: str):
        accept = "ESCALATE" not in text.upper().split("\n")[0]
        color = theme.GREEN if accept else theme.RED
        roles_label = QLabel(roles)
        roles_label.setProperty("cls", "meta")
        roles_label.setContentsMargins(14, 6, 14, 2)
        self._layout.addWidget(roles_label)
        banner = QLabel(("ACCEPTED" if accept else "ESCALATED") + f" · after {self._cycles or 1} cycle(s)")
        banner.setStyleSheet(f"color: {color}; font-weight: 650; padding: 8px 14px;")
        self._layout.addWidget(banner)
        self._cycle_label.setText("done")


class AssistantBlock(QWidget):
    def __init__(self, model: str):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        role = QLabel(f'ASSISTANT <span style="color:{theme.FAINT}; font-weight:500">· {display_name(model)}</span>')
        role.setProperty("cls", "role")
        role.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(role)
        self.body = layout

    def add_para(self, text: str):
        para = QLabel(text)
        para.setTextFormat(Qt.TextFormat.MarkdownText)
        para.setWordWrap(True)
        para.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        para.setOpenExternalLinks(True)
        self.body.addWidget(para)

    def add_chip(self, name: str, args: str = "") -> ToolChip:
        chip = ToolChip(name, args)
        self.body.addWidget(chip)
        return chip

    def add_tribunal(self, task: str) -> TribunalCard:
        card = TribunalCard(task)
        self.body.addWidget(card)
        return card

    def add_retry(self, on_click) -> QPushButton:
        button = QPushButton("↻ Retry")
        button.setProperty("cls", "flat")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(on_click)
        row = QHBoxLayout()
        row.addWidget(button)
        row.addStretch()
        self.body.addLayout(row)
        return button


class ChatView(QScrollArea):
    """One chat's transcript."""

    _BUBBLE_RATIO = 0.7  # user bubbles take at most this share of the width
    _BUBBLE_PADDING = 44  # theme bubble-user padding + border (30) plus rounding slack

    def __init__(self):
        super().__init__()
        self._bubbles: list[QLabel] = []
        self._last_user: tuple[QWidget, QLabel] | None = None
        self._edit: QWidget | None = None
        self.setWidgetResizable(True)
        inner = QWidget()
        inner.setProperty("cls", "transcript")
        self._layout = QVBoxLayout(inner)
        self._layout.setContentsMargins(28, 22, 28, 12)
        self._layout.setSpacing(14)
        self._layout.addStretch()
        # After the stretch, so it always sits at the bottom of the chat.
        self._typing = QLabel()
        self._typing.setProperty("cls", "meta")
        self._typing.hide()
        self._layout.addWidget(self._typing)
        self._typing_timer = QTimer(self)
        self._typing_timer.setInterval(400)
        self._typing_timer.timeout.connect(self._tick_typing)
        self._dots = 0
        self.setWidget(inner)
        self.verticalScrollBar().rangeChanged.connect(
            lambda _lo, hi: self.verticalScrollBar().setValue(hi)
        )

    def show_typing(self):
        self._dots = 0
        self._typing.setText("agent is typing")
        self._typing.show()
        self._typing_timer.start()

    def hide_typing(self):
        self._typing_timer.stop()
        self._typing.hide()

    def _tick_typing(self):
        self._dots = (self._dots + 1) % 4
        self._typing.setText(f"agent is typing{'.' * self._dots}")

    def _append(self, widget: QWidget):
        self._layout.insertWidget(self._layout.count() - 1, widget)

    def add_user(self, text: str):
        """The user's message: a lighter rounded bubble, right-aligned."""
        bubble = QLabel(text)
        bubble.setProperty("cls", "bubble-user")
        bubble.setWordWrap(True)
        bubble.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._bubbles.append(bubble)
        self._fit_bubble(bubble)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(bubble)
        container = QWidget()
        column = QVBoxLayout(container)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        column.addLayout(row)
        self._append(container)
        self._last_user = (container, bubble)

    def set_edit(self, on_edit, on_delete) -> None:
        """Edit/Delete buttons under the latest user message (replace any earlier ones)."""
        self.clear_edit()
        self._edit = QWidget()
        row = QHBoxLayout(self._edit)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch()
        for label, callback in (("✎ Edit", on_edit), ("🗑 Delete", on_delete)):
            button = QPushButton(label)
            button.setProperty("cls", "flat")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(callback)
            row.addWidget(button)
        self._last_user[0].layout().addWidget(self._edit)

    def clear_edit(self) -> None:
        if self._edit is not None:
            self._edit.deleteLater()
            self._edit = None

    def pop_user(self) -> None:
        """Remove the latest user message (it is being replaced by an edit)."""
        container, bubble = self._last_user
        self._bubbles.remove(bubble)
        self._edit = None
        container.setParent(None)
        container.deleteLater()

    def _fit_bubble(self, bubble: QLabel):
        """Hug the text up to the width cap: a word-wrapped QLabel otherwise
        collapses to a narrow column."""
        bubble.ensurePolished()  # measure with the stylesheet font, not the default
        metrics = bubble.fontMetrics()
        natural = max(metrics.horizontalAdvance(line) for line in bubble.text().split("\n"))
        bubble.setFixedWidth(min(natural + self._BUBBLE_PADDING, int(self.viewport().width() * self._BUBBLE_RATIO)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for bubble in self._bubbles:
            self._fit_bubble(bubble)

    def add_sys(self, text: str):
        note = QLabel(text)
        note.setProperty("cls", "sys")
        note.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        note.setWordWrap(True)
        self._append(note)

    def add_assistant(self, model: str) -> AssistantBlock:
        block = AssistantBlock(model)
        self._append(block)
        return block

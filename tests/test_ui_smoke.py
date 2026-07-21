# Offscreen smoke test: the window and every dialog must construct without a
# sandbox, a model server, or a display. Catches wiring/import breakage cheaply.

import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from src.ui.dialogs import (  # noqa: E402
    ApprovalDialog, EgressDialog, MemoryDialog, ModelsDialog, PolicyDialog,
    SettingsDialog, SkillsDialog,
)
from src.ui.main_window import MainWindow  # noqa: E402
from src.ui.settings import AppSettings  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_main_window_and_dialogs_construct(app, monkeypatch, tmp_path):
    monkeypatch.setenv("MEMORY", "off")
    monkeypatch.setattr("src.ui.store.DB_PATH", tmp_path / "chats.db")  # not the real history
    settings = AppSettings()
    monkeypatch.setattr(settings, "save", lambda: None)  # don't touch the real file
    window = MainWindow(settings)
    assert window.session is not None
    assert window.session.title == "New chat"

    for dialog in (
        ApprovalDialog({"tool": "run_shell", "args": {"command": "ls"}, "untrusted_from": "web_search"}),
        ModelsDialog(settings),
        SettingsDialog(settings),
        SkillsDialog(settings),
        PolicyDialog(settings),
        MemoryDialog(),
        EgressDialog([]),
    ):
        dialog.deleteLater()

    assert ApprovalDialog({"tool": "x", "args": {}}).decision == "no"  # safe default
    window.close()

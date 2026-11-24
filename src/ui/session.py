# One chat = one session: its own graph thread, sandbox (lazy — started on the
# first message), web-search budget, approval grants, and abort flag. The
# workspace directory persists when the chat or the app ends; only the
# container is torn down.

import os
import shutil
import threading
import uuid
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path

from src.modules.abort import abortable
from src.modules.governance import session_grants
from src.modules.models import use_models
from src.modules.sandbox import Sandbox
from src.modules.web_search import WebSearch

from .settings import AppSettings

WORKSPACE_ROOT = Path(__file__).resolve().parents[2] / "workspace"


class ChatSession:
    def __init__(self, settings: AppSettings, chat_id: str | None = None,
                 title: str = "New chat", created: str | None = None):
        self.id = chat_id or str(uuid.uuid4())
        self.title = title
        self.created = created or datetime.now().strftime("%H:%M")
        # Transcript restored from the store; fed back to the agent on the
        # first message after a restart, then cleared.
        self.restored: list[tuple[str, str]] = []
        # Last turn, so Retry can rewind the graph state to before it:
        # (message ids present before it, replayed history, prompt text).
        self.turn_started = ""  # UTC ISO time the last turn began; scopes its memory entries
        self.last_turn: tuple[set[str], list[tuple[str, str]], str] | None = None
        self.config = {"configurable": {"thread_id": self.id}}
        self.settings = settings
        self.grants: set[str] = set()
        self.abort = threading.Event()
        self.sandbox: Sandbox | None = None
        self.web_search: WebSearch | None = None

    @property
    def workspace(self) -> Path:
        return WORKSPACE_ROOT / self.id

    @property
    def started(self) -> bool:
        return self.sandbox is not None

    def ensure_started(self) -> None:
        """Start the sandbox + web search lazily (slow: container start), so it
        runs on the graph thread, never on the UI thread."""
        if self.started:
            return
        sandbox = Sandbox(
            self.id, WORKSPACE_ROOT,
            runtime=self.settings.runtime,
            skill_env=self.settings.sandbox_skill_env(),
        )
        sandbox.start()
        self.sandbox = sandbox
        self.web_search = WebSearch()

    @contextmanager
    def active(self):
        """Bind everything session-scoped for one graph run."""
        with ExitStack() as stack:
            stack.enter_context(self.sandbox.activate())
            stack.enter_context(self.web_search.activate())
            stack.enter_context(use_models(self.settings.selection()))
            stack.enter_context(session_grants(self.grants))
            stack.enter_context(abortable(self.abort))
            yield

    def stop(self) -> None:
        if self.sandbox is not None:
            self.sandbox.stop()  # workspace intentionally kept
            self.sandbox = None

    def delete(self) -> None:
        """Tear down the chat for good: container and workspace files."""
        if self.sandbox is not None:
            self.sandbox.stop(remove_workspace=True)
            self.sandbox = None
        elif self.workspace.exists():  # files dropped in before any run
            shutil.rmtree(self.workspace, ignore_errors=True)

    # --- workspace surface ---

    def files(self) -> list[Path]:
        """Regular files in the workspace, symlinks skipped (the agent controls
        this directory and could plant links to host paths)."""
        if not self.workspace.exists():
            return []
        out = []
        for root, _dirs, names in os.walk(self.workspace):
            for name in names:
                path = Path(root) / name
                if not path.is_symlink():
                    out.append(path)
        return sorted(out)

    def add_files(self, paths: list[str]) -> list[str]:
        """Copy host files into the workspace (the only host↔agent surface)."""
        self.workspace.mkdir(parents=True, exist_ok=True)
        names = []
        for raw in paths:
            source = Path(raw)
            if source.is_file():
                shutil.copy(source, self.workspace / source.name)
                names.append(source.name)
        return names

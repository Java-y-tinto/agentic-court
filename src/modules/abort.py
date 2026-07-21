# Cooperative run abort (the UI's Stop button). A session binds a shared
# threading.Event around each graph run; setting it from any thread makes the
# next checkpoint raise RunAborted, which ends the run cleanly. Checkpoints:
# before every LLM call (models.chat_model) and before each tool execution
# (governance). An MCP tool already executing in the container runs to
# completion first.
# ponytail: cooperative only — a wedged in-container tool is not killed; add a
# container restart on abort if that ever matters.

import threading
from contextlib import contextmanager
from contextvars import ContextVar


class RunAborted(RuntimeError):
    pass


_active: ContextVar[threading.Event | None] = ContextVar("abort_event", default=None)


@contextmanager
def abortable(event: threading.Event):
    """Bind an abort event for the current context (one graph run)."""
    token = _active.set(event)
    try:
        yield
    finally:
        _active.reset(token)


def aborted() -> bool:
    event = _active.get()
    return event is not None and event.is_set()


def check_abort() -> None:
    if aborted():
        raise RunAborted("Run stopped by user")

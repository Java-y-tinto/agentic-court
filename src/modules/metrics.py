# Per-run telemetry for the evaluation phase. Same ContextVar session pattern
# as sandbox/search/models: the benchmark harness binds a RunMetrics collector
# with track_run(), and instrumented code reports through the emit_* functions,
# which no-op when no collector is active — normal (non-benchmark) runs pay
# nothing and change nothing.

import time
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar


class RunMetrics:
    def __init__(self, **labels):
        self.labels = labels
        self.tool_calls: Counter[str] = Counter()      # per tool name
        self.outcomes: Counter[str] = Counter()        # allowed/denied/approved/rejected
        self.verdicts: list[str] = []                  # judge verdict per cycle
        self.cycles = 0                                # worker cycles started
        self.memory_recalls = 0
        self.memory_records = 0
        self.wall_seconds = 0.0

    def as_row(self) -> dict:
        """Flat dict for csv.DictWriter."""
        return {
            **self.labels,
            "wall_seconds": round(self.wall_seconds, 3),
            "cycles": self.cycles,
            "verdicts": "|".join(self.verdicts),
            "final_verdict": self.verdicts[-1] if self.verdicts else "",
            "tool_calls": sum(self.tool_calls.values()),
            "tool_breakdown": "|".join(f"{name}:{n}" for name, n in sorted(self.tool_calls.items())),
            "denied": self.outcomes["denied"],
            "memory_recalls": self.memory_recalls,
            "memory_records": self.memory_records,
        }


_active: ContextVar[RunMetrics | None] = ContextVar("active_metrics", default=None)


@contextmanager
def track_run(**labels):
    """Collect metrics for everything executed inside the context."""
    metrics = RunMetrics(**labels)
    token = _active.set(metrics)
    start = time.perf_counter()
    try:
        yield metrics
    finally:
        metrics.wall_seconds = time.perf_counter() - start
        _active.reset(token)


def emit_tool_call(name: str, outcome: str) -> None:
    metrics = _active.get()
    if metrics is not None:
        metrics.tool_calls[name] += 1
        metrics.outcomes[outcome] += 1


def emit_cycle() -> None:
    metrics = _active.get()
    if metrics is not None:
        metrics.cycles += 1


def emit_verdict(verdict: str) -> None:
    metrics = _active.get()
    if metrics is not None:
        metrics.verdicts.append(verdict)


def emit_memory(recalled: int = 0, recorded: int = 0) -> None:
    metrics = _active.get()
    if metrics is not None:
        metrics.memory_recalls += recalled
        metrics.memory_records += recorded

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
        self.llm_calls = 0
        self.input_tokens: Counter[str] = Counter()    # per role (worker/inspector/judge/agent/...)
        self.output_tokens: Counter[str] = Counter()   # per role
        self.llm_seconds = 0.0                         # time spent inside LLM invocations
        self.fabricated_tool_calls = 0                 # calls to tools that don't exist

    def as_row(self) -> dict:
        """Flat dict for csv.DictWriter."""
        return {
            **self.labels,
            "wall_seconds": round(self.wall_seconds, 3),
            "cycles": self.cycles,
            "verdicts": "|".join(self.verdicts),
            "final_verdict": self.verdicts[-1] if self.verdicts else "",
            "llm_calls": self.llm_calls,
            "llm_seconds": round(self.llm_seconds, 3),
            "input_tokens": sum(self.input_tokens.values()),
            "output_tokens": sum(self.output_tokens.values()),
            "tokens_by_role": "|".join(
                f"{role}:{self.input_tokens[role]}+{self.output_tokens[role]}"
                for role in sorted(self.input_tokens)
            ),
            "tool_calls": sum(self.tool_calls.values()),
            "tool_breakdown": "|".join(f"{name}:{n}" for name, n in sorted(self.tool_calls.items())),
            "denied": self.outcomes["denied"],
            "fabricated_tool_calls": self.fabricated_tool_calls,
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


def emit_fabricated_tool() -> None:
    """The model called a tool that is not in the registry — a hallucinated
    capability, counted separately from policy denials of real tools."""
    metrics = _active.get()
    if metrics is not None:
        metrics.fabricated_tool_calls += 1


def timed_invoke(role: str, runnable, messages):
    """Invoke a chat runnable, attributing latency and token usage to `role`.
    Token counts come from the response's `usage_metadata` (LangChain-standard,
    populated by ChatOllama and the cloud providers); responses without it
    still count as a call. Without a collector this is a plain invoke."""
    metrics = _active.get()
    if metrics is None:
        return runnable.invoke(messages)
    start = time.perf_counter()
    response = runnable.invoke(messages)
    metrics.llm_seconds += time.perf_counter() - start
    metrics.llm_calls += 1
    usage = getattr(response, "usage_metadata", None) or {}
    metrics.input_tokens[role] += usage.get("input_tokens", 0)
    metrics.output_tokens[role] += usage.get("output_tokens", 0)
    return response

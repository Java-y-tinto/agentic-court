"""Automatic hallucination measures for the benchmark harness.

Two signals are computable without a human or a second model:

- Numeric grounding: a number asserted in the final answer that appears
  neither in the task prompt nor in any tool output was never computed —
  the model stated a result it made up. Values are compared as floats, so
  formatting differences (600.75 vs 600.750) don't count as claims.
- Confabulated success: the run produced a confident final answer, did not
  escalate, and the task's objective checker refutes it. The tribunal is
  supposed to convert wrong answers into retries or escalations; a wrong
  *accepted* answer is the hallucination the architecture exists to catch.

Both are per-run ingredients; rates are computed across runs at analysis time.
"""

import re

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _values(text: str) -> set[float]:
    return {float(m) for m in _NUMBER.findall(text)}


def numeric_grounding(answer: str, sources: list[str]) -> tuple[int, int]:
    """(claims, ungrounded): numeric values asserted in `answer`, and how many
    of them appear in none of the `sources` (task prompt + tool outputs)."""
    claims = _values(answer)
    grounded: set[float] = set().union(*map(_values, sources))
    return len(claims), len(claims - grounded)


def confabulated(passed: bool | None, outcome: str, answer: str) -> bool | str:
    """True when the run asserted an answer that objective grading refutes
    without escalating; '' when the task is ungraded or no answer was given."""
    if passed is None or not answer.strip():
        return ""
    return passed is False and outcome != "escalate"

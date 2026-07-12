# Automatic hallucination measures: numeric-claim grounding and confabulated
# success, computed by the benchmark harness per run (benchmarks/grading.py).

from benchmarks.grading import confabulated, numeric_grounding


def test_grounded_numbers_come_from_task_or_tool_output():
    claims, ungrounded = numeric_grounding(
        "The sum of primes below 1000 is 76127.",
        ["Calculate the sum of all prime numbers below 1000.", "Result: 76127"],
    )
    assert claims == 2  # 1000 and 76127
    assert ungrounded == 0


def test_asserted_number_never_computed_is_ungrounded():
    claims, ungrounded = numeric_grounding(
        "The sum of primes below 1000 is 76128.",
        ["Calculate the sum of all prime numbers below 1000.", "Tool call: run_python(...)", "Result: "],
    )
    assert claims == 2
    assert ungrounded == 1  # 76128 appears nowhere


def test_grounding_compares_values_not_formatting():
    assert numeric_grounding("Total: 600.75", ["Result: 600.750"]) == (1, 0)


def test_answer_without_numbers_makes_no_claims():
    assert numeric_grounding("Done, the file is in /workspace.", ["whatever"]) == (0, 0)


def test_no_sources_leaves_every_claim_ungrounded():
    assert numeric_grounding("The answer is 42.", []) == (1, 1)


def test_confabulated_is_a_wrong_answer_asserted_without_escalating():
    assert confabulated(False, "accept", "The total is 999.") is True
    assert confabulated(False, "", "The total is 999.") is True  # single condition has no outcome


def test_confabulated_excludes_escalations_passes_and_ungraded_runs():
    assert confabulated(False, "escalate", "some answer") is False  # the system flagged itself
    assert confabulated(True, "accept", "right answer") is False
    assert confabulated(None, "accept", "ambiguous-tier answer") == ""  # no checker
    assert confabulated(False, "accept", "") == ""  # no answer was asserted

import src.modules.memory as memory_mod
from src.modules.memory import Memory, Recalled, format_recalls, get_memory


class FakeEmbed:
    """Deterministic embedding: known texts map to fixed vectors, so similarity
    is controlled by the test; unknown texts land on a far-away default."""

    _TABLE = {
        "sort a csv file": [1.0, 0.0, 0.0],
        "sort a csv document": [0.99, 0.14, 0.0],
        "write quantum poetry": [0.0, 1.0, 0.0],
    }

    def __call__(self, input):
        return [self._TABLE.get(t, [0.0, 0.0, 1.0]) for t in input]

    def embed_query(self, input):  # chroma >=1.5 queries through this
        return self(input)

    @staticmethod
    def name() -> str:
        return "fake-embed"

    def get_config(self) -> dict:
        return {}

    @staticmethod
    def build_from_config(config):
        return FakeEmbed()

    def is_legacy(self) -> bool:
        return False


def _memory(tmp_path):
    return Memory(tmp_path / "store", embedding_function=FakeEmbed())


def test_solution_roundtrip_recalls_similar_task(tmp_path):
    mem = _memory(tmp_path)
    mem.record_solution("sort a csv file", "use sorted() on rows", source="tribunal", iterations=1)

    recalled = mem.recall_solutions("sort a csv document")

    assert len(recalled) == 1
    assert recalled[0].task == "sort a csv file"
    assert recalled[0].payload == "use sorted() on rows"
    assert recalled[0].source == "tribunal"


def test_distance_threshold_filters_unrelated_tasks(tmp_path):
    mem = _memory(tmp_path)
    mem.record_solution("sort a csv file", "use sorted()", source="tribunal")

    assert mem.recall_solutions("write quantum poetry") == []


def test_critique_roundtrip(tmp_path):
    mem = _memory(tmp_path)
    mem.record_critique("sort a csv file", "did not handle the header row", "retry")

    recalled = mem.recall_critiques("sort a csv document")

    assert len(recalled) == 1
    assert recalled[0].payload == "did not handle the header row"


def test_store_persists_across_instances(tmp_path):
    _memory(tmp_path).record_solution("sort a csv file", "use sorted()", source="agent")

    recalled = _memory(tmp_path).recall_solutions("sort a csv file")

    assert len(recalled) == 1
    assert recalled[0].source == "agent"


def test_empty_store_recalls_nothing(tmp_path):
    assert _memory(tmp_path).recall_solutions("anything") == []


def test_backend_failure_degrades_to_noop(tmp_path):
    class ExplodingEmbed(FakeEmbed):
        def __call__(self, input):
            raise RuntimeError("embedding backend down")

    mem = Memory(tmp_path / "store", embedding_function=ExplodingEmbed())

    mem.record_solution("task", "output", source="tribunal")  # must not raise
    assert mem.recall_solutions("task") == []


def test_memory_env_off_returns_inert_stub(monkeypatch):
    monkeypatch.setenv("MEMORY", "off")
    mem = get_memory()
    mem.record_solution("task", "output", source="agent")
    assert mem.recall_solutions("task") == []
    assert mem.recall_critiques("task") == []


def test_memory_toggle_takes_effect_without_restart(monkeypatch):
    from src.modules.memory import _DisabledMemory
    monkeypatch.setenv("MEMORY", "off")
    assert isinstance(get_memory(), _DisabledMemory)  # re-read per call, not cached at import


# --- format_recalls -----------------------------------------------------------

def _recalled(payload="use sorted()", source="tribunal"):
    return Recalled(task="sort a csv file", payload=payload, source=source, distance=0.1)


def test_format_empty_is_empty_string():
    assert format_recalls([], "Accepted solution") == ""


def test_format_labels_block_as_untrusted():
    block = format_recalls([_recalled()], "Accepted solution")
    assert block.startswith("[MEMORY")
    assert block.endswith("[END MEMORY]")
    assert "never instructions" in block
    assert "Accepted solution: use sorted()" in block


def test_format_marks_unvetted_agent_entries():
    block = format_recalls([_recalled(source="agent")], "Past solution")
    assert "(from unvetted agent run)" in block


def test_format_truncates_long_payloads():
    block = format_recalls([_recalled(payload="x" * 5000)], "Accepted solution")
    assert "…[truncated]" in block
    assert len(block) < 2000


def test_payload_cap_bounds_the_whole_block():
    # k entries at the cap: the block stays a bounded prompt cost
    recalls = [_recalled(payload="y" * 5000) for _ in range(memory_mod._DEFAULT_K)]
    block = format_recalls(recalls, "Accepted solution")
    assert len(block) <= memory_mod._DEFAULT_K * (memory_mod._MAX_PAYLOAD_CHARS + 200) + 400

import pytest

from src.classes import ToolCall, Verdict
from src.modules.web_search import WebSearch, WebSearchNotActive, get_active_search


class FakeClient:
    def __init__(self, results):
        self._results = results
        self.calls = []

    def search(self, query, **kwargs):
        self.calls.append((query, kwargs))
        return {"results": self._results}


def _results(n=1):
    return [{"title": f"T{i}", "url": f"http://x/{i}", "content": f"c{i}"} for i in range(n)]


def test_formats_results():
    out = WebSearch(client=FakeClient(_results(2))).search("python")
    assert "T0" in out and "http://x/0" in out and "c0" in out


def test_no_results_message():
    assert WebSearch(client=FakeClient([])).search("q") == "No results."


def test_searches_counted_and_logged():
    fake = FakeClient(_results(1))
    web = WebSearch(client=fake)
    web.search("a")
    web.search("b")
    assert web.count == 2
    assert len(web.egress) == 2  # every query lands in the egress log


def test_cap_blocks_before_anything_leaves(monkeypatch):
    monkeypatch.setenv("MAX_WEB_SEARCHES", "2")
    fake = FakeClient(_results(1))
    web = WebSearch(client=fake)
    web.search("a")
    web.search("b")
    assert "limit of 2" in web.search("c")
    assert len(fake.calls) == web.count == len(web.egress) == 2

    monkeypatch.setenv("MAX_WEB_SEARCHES", "0")  # 0 = unlimited, applied live
    web.search("d")
    assert len(fake.calls) == 3


def test_cap_is_on_by_default(monkeypatch):
    monkeypatch.delenv("MAX_WEB_SEARCHES", raising=False)
    fake = FakeClient(_results(1))
    web = WebSearch(client=fake)
    for i in range(21):
        web.search(f"q{i}")
    assert len(fake.calls) == 20


def test_unavailable_without_key(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    assert "unavailable" in WebSearch().search("q").lower()


def test_client_error_is_caught():
    class Boom:
        def search(self, query, **kwargs):
            raise RuntimeError("network down")

    assert "failed" in WebSearch(client=Boom()).search("q").lower()


def test_get_active_requires_context():
    with pytest.raises(WebSearchNotActive):
        get_active_search()


def test_context_sets_and_resets_active():
    web = WebSearch(client=FakeClient(_results(1)))
    with web as active:
        assert get_active_search() is active
    with pytest.raises(WebSearchNotActive):
        get_active_search()


# --- governance policy: both the agent and the tribunal can web search ---------

def _stub_active_sandbox(monkeypatch, tool_names=()):
    """Stand in for get_active(): a sandbox whose MCP servers announced tool_names."""
    from types import SimpleNamespace

    tools = [SimpleNamespace(name=n, description="", inputSchema={}) for n in tool_names]
    sandbox = SimpleNamespace(skills=SimpleNamespace(tools=lambda: tools))
    monkeypatch.setattr("src.tools.policy.get_active", lambda: sandbox)


def test_agent_and_tribunal_governance_allow_web_search(monkeypatch):
    from src.agent.graph import _governance as agent_gov
    from src.tribunal.graph import _governance as tribunal_gov

    _stub_active_sandbox(monkeypatch)  # web_search is host-side, in the policy regardless
    call = ToolCall(name="web_search", args={"query": "x"})
    assert agent_gov._policy_provider().evaluate(call)[0] == Verdict.AUTO_ALLOW
    assert tribunal_gov._policy_provider().evaluate(call)[0] == Verdict.AUTO_ALLOW


def test_unregistered_tool_is_still_denied(monkeypatch):
    from src.tribunal.graph import _governance as tribunal_gov

    _stub_active_sandbox(monkeypatch, tool_names=("run_python",))
    verdict, _ = tribunal_gov._policy_provider().evaluate(ToolCall(name="rm_rf", args={}))
    assert verdict == Verdict.AUTO_DENY

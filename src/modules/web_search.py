# Host-side web search. Boundary tools execute in the governance layer, never in
# the sandbox, so the API key stays on the host (credential blindness). Egress is
# bounded here by hard controls — search-only, logged — rather than by a
# per-call approval prompt. The backend is pluggable (Tavily today; SearXNG
# or DuckDuckGo are drop-in replacements behind SearchClient).

import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from .logger import logger

# The only network destination web search talks to (Tavily backend).
TAVILY_HOST = "api.tavily.com"

# Soft egress signal: past this many searches the UI flags the counter and a
# warning is logged once. Detective, not preventive — the preventive control
# against repeated-query exfiltration is the opt-in cap below.
SEARCH_WARN_THRESHOLD = 20


def max_web_searches() -> int:
    """Hard per-session search cap; 0 (the default) means unlimited. Read per
    call, so a settings change applies to running sessions."""
    return int(os.getenv("MAX_WEB_SEARCHES", "0"))


@dataclass(frozen=True)
class EgressEvent:
    """One thing that left the machine: when, through which tool, to where."""

    at: str  # HH:MM:SS
    tool: str
    dest: str
    what: str


class SearchClient(Protocol):
    """Minimal interface WebSearch needs from a search backend."""

    def search(self, query: str, **kwargs: Any) -> dict[str, Any]: ...


class WebSearchNotActive(RuntimeError):
    pass


# ContextVar (mirrors the sandbox) so concurrent sessions don't share a counter.
_active: ContextVar["WebSearch | None"] = ContextVar("active_web_search", default=None)


def get_active_search() -> "WebSearch":
    web_search = _active.get()
    if web_search is None:
        raise WebSearchNotActive("No web search session is active")
    return web_search


class WebSearch:
    """Per-session web search with egress controls. Inject `client` for tests;
    otherwise a Tavily client is built from TAVILY_API_KEY (None if unset, which
    degrades to a clear 'unavailable' message rather than crashing the session)."""

    def __init__(
        self,
        *,
        client: SearchClient | None = None,
        max_results: int = 5,
    ):
        self._max_results = max_results
        self._count = 0
        self._client = client if client is not None else _build_tavily_client()
        self.egress: list[EgressEvent] = []  # everything that left the machine
        self.taint: str = ""  # where untrusted external content entered, if anywhere

    @property
    def count(self) -> int:
        return self._count

    def search(self, query: str) -> str:
        if self._client is None:
            return "Web search is unavailable: TAVILY_API_KEY is not configured."
        cap = max_web_searches()
        if cap > 0 and self._count >= cap:
            logger.warning("[WebSearch] blocked, session cap of %d reached: query=%r", cap, query)
            return (f"Web search blocked: the session limit of {cap} searches is reached. "
                    "Do not retry; continue with the information you already have.")
        self._count += 1
        logger.info("[WebSearch] (%d) query=%r", self._count, query)
        if self._count == SEARCH_WARN_THRESHOLD:
            logger.warning(
                "[WebSearch] %d searches this session — high egress volume, "
                "check for repeated-query exfiltration", self._count,
            )
        self.egress.append(EgressEvent(
            at=datetime.now().strftime("%H:%M:%S"),
            tool="web_search", dest=TAVILY_HOST, what=f"query {query!r}",
        ))
        try:
            response = self._client.search(query, max_results=self._max_results)
        except Exception as exc:  # external API boundary
            logger.warning("[WebSearch] query failed: %s", exc)
            return f"Web search failed: {exc}"
        self.taint = f"web_search ({TAVILY_HOST})"
        return _format_results(response)

    @contextmanager
    def activate(self):
        """Bind this web-search session as active for the current context. For
        server/UI use, where ContextVars don't cross threads: create once per
        session (the search counter is per-instance), activate() around each
        request."""
        token = _active.set(self)
        try:
            yield self
        finally:
            _active.reset(token)

    def __enter__(self) -> "WebSearch":
        self._token = _active.set(self)
        return self

    def __exit__(self, *_: object) -> bool:
        _active.reset(self._token)
        return False


def _build_tavily_client() -> SearchClient | None:
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return None
    from tavily import TavilyClient

    return TavilyClient(api_key=api_key)


def _format_results(response: dict[str, Any]) -> str:
    results = response.get("results", []) if isinstance(response, dict) else []
    if not results:
        return "No results."
    blocks = []
    for item in results:
        title = item.get("title", "(untitled)")
        url = item.get("url", "")
        content = item.get("content", "").strip()
        blocks.append(f"- {title} ({url})\n  {content}")
    return "\n".join(blocks)

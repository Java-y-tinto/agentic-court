# Model factory. Every LLM the platform runs is built here from a
# "provider:model" spec, so the model is a per-session user choice, not a
# hard-coded dependency. Local-first: a bare model name means Ollama, and no
# cloud SDK is imported unless its provider is actually selected. API keys for
# cloud providers live in .env and are read by the provider SDK host-side —
# LLM calls are host-trusted orchestration, so the sandbox's credential
# blindness is unaffected.

import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import cache
from importlib import import_module
from typing import Literal

from langchain_core.language_models.chat_models import BaseChatModel

# provider -> (integration package, chat class). Imported lazily: only the
# selected provider's package is needed, and only Ollama's ships by default
# (the rest are optional extras in pyproject.toml).
_PROVIDERS: dict[str, tuple[str, str]] = {
    "ollama": ("langchain_ollama", "ChatOllama"),
    "openai": ("langchain_openai", "ChatOpenAI"),
    "anthropic": ("langchain_anthropic", "ChatAnthropic"),
    "google": ("langchain_google_genai", "ChatGoogleGenerativeAI"),
    "groq": ("langchain_groq", "ChatGroq"),
    "mistral": ("langchain_mistralai", "ChatMistralAI"),
}

_DEFAULT_SPEC = "qwen2.5"

Role = Literal["agent", "worker", "inspector", "judge"]


def parse_spec(spec: str) -> tuple[str, str]:
    """Split "provider:model" into (provider, model). Anything without a known
    provider prefix is an Ollama model — including tagged names like
    "deepseek-r1:14b", which is why only known prefixes count as providers."""
    head, sep, rest = spec.partition(":")
    if sep and head.strip().lower() in _PROVIDERS:
        return head.strip().lower(), rest.strip()
    return "ollama", spec.strip()


@cache
def build_chat_model(spec: str) -> BaseChatModel:
    """A chat model instance for a spec; cached so one session's calls share a
    client. Provider credentials (OPENAI_API_KEY, ...) are read from the
    environment by the provider SDK itself."""
    provider, model = parse_spec(spec)
    package, class_name = _PROVIDERS[provider]
    try:
        module = import_module(package)
    except ImportError as exc:
        raise RuntimeError(
            f"Model provider {provider!r} requires the {package} package "
            f"(uv add {package.replace('_', '-')})"
        ) from exc
    kwargs: dict = {}
    if provider == "ollama":
        kwargs["base_url"] = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    return getattr(module, class_name)(model=model, **kwargs)


@dataclass(frozen=True)
class ModelSelection:
    """The models one session runs on. `model` drives the agent, worker and
    inspector; `judge` is selected separately to mitigate self-evaluation bias
    (the same model judging its own output)."""

    model: str
    judge: str


def default_selection() -> ModelSelection:
    model = os.getenv("MODEL", _DEFAULT_SPEC)
    return ModelSelection(model=model, judge=os.getenv("JUDGE_MODEL", model))


# Same session pattern as the sandbox and web search: a UI activates its
# session's selection around each request; the CLI falls through to env
# defaults without activating anything.
_active: ContextVar[ModelSelection | None] = ContextVar("active_models", default=None)


def active_selection() -> ModelSelection:
    return _active.get() or default_selection()


@contextmanager
def use_models(selection: ModelSelection):
    """Bind a model selection for the current context."""
    token = _active.set(selection)
    try:
        yield
    finally:
        _active.reset(token)


def chat_model(role: Role) -> BaseChatModel:
    """The chat model a graph node should use, resolved per call so a session's
    selection (or a mid-session change) always applies."""
    selection = active_selection()
    return build_chat_model(selection.judge if role == "judge" else selection.model)

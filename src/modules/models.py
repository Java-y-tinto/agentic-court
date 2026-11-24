# Model factory. Every LLM the platform runs is built here from a
# "provider:model?param=value" spec, so the model — and its parameters
# (temperature, num_ctx, ...) — is a per-session user choice, not a hard-coded
# dependency. Local-first: a bare model name means Ollama, and no cloud SDK is
# imported unless its provider is actually selected. API keys for cloud
# providers live in .env and are read by the provider SDK host-side — LLM
# calls are host-trusted orchestration, so the sandbox's credential blindness
# is unaffected.

import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import cache
from importlib import import_module
from typing import Literal
from urllib.parse import parse_qsl

from langchain_core.language_models.chat_models import BaseChatModel

from .abort import check_abort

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


def ollama_base_url() -> str:
    """The one place the Ollama endpoint default lives; every module that talks
    to Ollama (chat, embeddings, capability probes) resolves it here."""
    return os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")


def _coerce(value: str) -> int | float | bool | str:
    for cast in (int, float):
        try:
            return cast(value)
        except ValueError:
            pass
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    return value


def parse_spec(spec: str) -> tuple[str, str, dict]:
    """Split "provider:model?param=value&..." into (provider, model, params).
    Anything without a known provider prefix is an Ollama model — including
    tagged names like "deepseek-r1:14b", which is why only known prefixes count
    as providers. Params (e.g. "qwen2.5?temperature=0.2&num_ctx=8192") become
    constructor kwargs for the provider class, values coerced int → float →
    bool → str; the provider SDK validates them."""
    base, _, query = spec.partition("?")
    params = {key: _coerce(value) for key, value in parse_qsl(query)}
    head, sep, rest = base.partition(":")
    if sep and head.strip().lower() in _PROVIDERS:
        return head.strip().lower(), rest.strip(), params
    return "ollama", base.strip(), params


def redact_spec(spec: str) -> str:
    """A spec safe to display or persist: the api_key param (which Models-UI
    connections embed) is replaced, every other param kept."""
    base, sep, query = spec.partition("?")
    params = [(k, "***" if k == "api_key" else v) for k, v in parse_qsl(query)]
    return base + sep + "&".join(f"{k}={v}" for k, v in params)


def display_name(spec: str) -> str:
    """Just the model name for UI labels: no provider prefix, no params."""
    return parse_spec(spec)[1]


@cache
def build_chat_model(spec: str) -> BaseChatModel:
    """A chat model instance for a spec; cached so one session's calls share a
    client. Provider credentials (OPENAI_API_KEY, ...) are read from the
    environment by the provider SDK itself."""
    provider, model, params = parse_spec(spec)
    package, class_name = _PROVIDERS[provider]
    try:
        module = import_module(package)
    except ImportError as exc:
        raise RuntimeError(
            f"Model provider {provider!r} requires the {package} package "
            f"(uv sync --extra {provider})"
        ) from exc
    kwargs: dict = dict(params)
    if provider == "ollama":
        kwargs.setdefault("base_url", ollama_base_url())
    return getattr(module, class_name)(model=model, **kwargs)


@dataclass(frozen=True)
class ModelSelection:
    """The models one session runs on. `model` drives the agent; worker and
    inspector follow it unless overridden per role; `judge` is selected
    separately to mitigate self-evaluation bias (the same model judging its
    own output)."""

    model: str
    judge: str
    worker: str = ""  # blank = same as model
    inspector: str = ""  # blank = same as model

    def for_role(self, role: Role) -> str:
        if role == "judge":
            return self.judge
        if role == "worker":
            return self.worker or self.model
        if role == "inspector":
            return self.inspector or self.model
        return self.model

    @classmethod
    def from_specs(cls, model_spec: str | None, judge_spec: str | None) -> "ModelSelection":
        """User-typed specs (UI dropdowns, CLI flags) as a selection: a blank
        model falls back to the env default, a blank judge follows the model."""
        model = (model_spec or "").strip() or default_selection().model
        return cls(model=model, judge=(judge_spec or "").strip() or model)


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
    selection (or a mid-session change) always applies. Every graph node calls
    this right before invoking, which makes it the one choke point for the
    cooperative run abort."""
    check_abort()
    return build_chat_model(active_selection().for_role(role))

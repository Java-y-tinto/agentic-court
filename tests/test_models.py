"""Model factory: spec parsing, lazy provider construction, and per-session
role resolution."""

from importlib.util import find_spec

import pytest
from langchain_ollama import ChatOllama

from src.modules import models
from src.modules.models import (
    ModelSelection,
    build_chat_model,
    chat_model,
    default_selection,
    parse_spec,
    use_models,
)


# --- parse_spec -------------------------------------------------------------

@pytest.mark.parametrize("spec,expected", [
    ("qwen2.5", ("ollama", "qwen2.5", {})),
    ("ollama:qwen2.5", ("ollama", "qwen2.5", {})),
    ("openai:gpt-4o-mini", ("openai", "gpt-4o-mini", {})),
    ("Anthropic:claude-sonnet-5", ("anthropic", "claude-sonnet-5", {})),
    # Ollama tags contain colons; only known provider prefixes split.
    ("deepseek-r1:14b", ("ollama", "deepseek-r1:14b", {})),
    ("ollama:qwen2.5:7b", ("ollama", "qwen2.5:7b", {})),
    # Query-string params become constructor kwargs, values coerced by type.
    ("qwen2.5?temperature=0.2", ("ollama", "qwen2.5", {"temperature": 0.2})),
    ("deepseek-r1:14b?temperature=0&num_ctx=8192",
     ("ollama", "deepseek-r1:14b", {"temperature": 0, "num_ctx": 8192})),
    ("openai:gpt-4o-mini?temperature=0.0&verbose=true&reasoning_effort=low",
     ("openai", "gpt-4o-mini",
      {"temperature": 0.0, "verbose": True, "reasoning_effort": "low"})),
])
def test_parse_spec(spec, expected):
    assert parse_spec(spec) == expected


# --- build_chat_model -------------------------------------------------------

def test_builds_ollama_model_with_base_url(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://elsewhere:11434")
    build_chat_model.cache_clear()
    llm = build_chat_model("some-local-model")
    assert isinstance(llm, ChatOllama)
    assert llm.model == "some-local-model"
    assert llm.base_url == "http://elsewhere:11434"


def test_same_spec_shares_an_instance():
    assert build_chat_model("qwen2.5") is build_chat_model("qwen2.5")


def test_spec_params_land_on_the_model():
    llm = build_chat_model("some-model?temperature=0.25&num_ctx=4096")
    assert llm.temperature == 0.25
    assert llm.num_ctx == 4096


def test_specs_with_different_params_are_different_instances():
    assert build_chat_model("qwen2.5?temperature=0") is not build_chat_model("qwen2.5?temperature=1")


@pytest.mark.skipif(
    find_spec("langchain_openai") is not None,
    reason="provider package installed; the missing-package error cannot occur",
)
def test_missing_provider_package_says_how_to_install():
    with pytest.raises(RuntimeError, match="uv add langchain-openai"):
        build_chat_model("openai:gpt-4o-mini")


# --- selection and roles ----------------------------------------------------

def test_default_selection_from_env(monkeypatch):
    monkeypatch.setenv("MODEL", "big-model")
    monkeypatch.delenv("JUDGE_MODEL", raising=False)
    assert default_selection() == ModelSelection(model="big-model", judge="big-model")

    monkeypatch.setenv("JUDGE_MODEL", "other-judge")
    assert default_selection().judge == "other-judge"


def test_active_selection_resolves_roles():
    with use_models(ModelSelection(model="worker-model", judge="judge-model")):
        assert chat_model("agent").model == "worker-model"
        assert chat_model("worker").model == "worker-model"
        assert chat_model("inspector").model == "worker-model"
        assert chat_model("judge").model == "judge-model"


def test_selection_resets_after_context(monkeypatch):
    monkeypatch.setenv("MODEL", "env-default")
    with use_models(ModelSelection(model="session-model", judge="session-model")):
        pass
    assert models.active_selection().model == "env-default"


def test_redact_spec_hides_only_the_api_key():
    spec = "openai:deepseek/x?base_url=https://openrouter.ai/api/v1&api_key=sk-or-secret"
    assert models.redact_spec(spec) == "openai:deepseek/x?base_url=https://openrouter.ai/api/v1&api_key=***"
    assert models.redact_spec("qwen2.5") == "qwen2.5"


def test_display_name_is_bare_model():
    assert models.display_name("openai:deepseek/x?base_url=https://o.ai/v1&api_key=sk") == "deepseek/x"
    assert models.display_name("qwen2.5?temperature=0.2") == "qwen2.5"

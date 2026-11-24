# Model backend connections for the Models UI. A connection is an inference
# endpoint (local Ollama/llama.cpp/KoboldCpp, or an OpenAI-compatible API) whose
# models hydrate the per-role dropdowns. Detection and spec-building only —
# persistence lives with the UI settings. Everything non-Ollama speaks the
# OpenAI-compatible API and maps onto the "openai:" provider of the model
# factory (requires the openai extra: uv sync --extra openai).

import json
import urllib.request
from dataclasses import dataclass, field

from .models import ollama_base_url

_TIMEOUT = 6  # seconds; detection is a local or single HTTPS round-trip


@dataclass(frozen=True)
class Backend:
    label: str
    default_url: str
    needs_key: bool
    needs_model_name: bool  # catalog too large to add wholesale (OpenRouter): user picks one id


BACKENDS: dict[str, Backend] = {
    "ollama": Backend("Ollama", "", False, False),  # default_url resolved at call time
    "llamacpp": Backend("llama.cpp", "http://localhost:8080/v1", False, False),
    "koboldcpp": Backend("KoboldCpp", "http://localhost:5001/v1", False, False),
    "openrouter": Backend("OpenRouter", "https://openrouter.ai/api/v1", True, True),
    "generic": Backend("Generic (OpenAI-compatible)", "", True, False),
}


@dataclass
class Connection:
    backend: str
    url: str
    api_key: str = ""
    models: list[str] = field(default_factory=list)


def default_url(backend: str) -> str:
    if backend == "ollama":
        return ollama_base_url()
    return BACKENDS[backend].default_url


def _get_json(url: str, api_key: str = "") -> dict:
    request = urllib.request.Request(url)
    if api_key:
        request.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:
        return json.load(response)


def detect_models(backend: str, url: str, api_key: str = "") -> list[str]:
    """The models an endpoint serves. Raises on an unreachable endpoint — the
    UI shows the error instead of adding a dead connection."""
    if backend == "ollama":
        data = _get_json(f"{url.rstrip('/')}/api/tags")
        return sorted(m["name"] for m in data.get("models", []))
    data = _get_json(f"{url.rstrip('/')}/models", api_key)
    return sorted(m["id"] for m in data.get("data", []))


def model_spec(connection: Connection, model: str) -> str:
    """The model-factory spec ("provider:model?param=…") for a model served by
    this connection. The api_key rides in the spec as a constructor kwarg for
    ChatOpenAI — host-side orchestration config, never visible to the sandbox."""
    if connection.backend == "ollama":
        if connection.url.rstrip("/") == ollama_base_url().rstrip("/"):
            return model
        return f"{model}?base_url={connection.url}"
    spec = f"openai:{model}?base_url={connection.url.rstrip('/')}"
    # Local OpenAI-compatible servers ignore the key but the SDK requires one.
    return f"{spec}&api_key={connection.api_key or 'not-needed'}"

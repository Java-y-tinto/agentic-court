# Host-side image loading for multimodal models. The workspace bind mount is
# readable from the host, so governance reads the file directly and returns an
# image_url content block, which langchain-ollama converts to the Ollama
# `images` field. Only offered (vision_tools) when the configured model reports
# the "vision" capability. Not a boundary crossing: the workspace is already
# the shared surface, and nothing leaves the host — so AUTO_ALLOW.

import base64
import os
from functools import cache

from langchain_core.tools import tool

from src.modules.logger import logger
from src.modules.models import active_selection, parse_spec
from src.modules.sandbox import get_active

_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
_MAX_BYTES = 10 * 1024 * 1024


@tool
def load_image(path: str) -> list | str:
    """Load an image file from /workspace into your context so you can see it.
    Supported formats: png, jpg, jpeg, webp, gif."""
    workspace = get_active().workspace.resolve()
    rel = path.removeprefix("/workspace").lstrip("/")
    # resolve() follows symlinks: the agent can plant links to host paths in
    # the workspace, and this runs host-side — the check must see the real target
    target = (workspace / rel).resolve()
    if not target.is_relative_to(workspace):
        return f"Error: path escapes /workspace: {path!r}"
    mime = _MIME.get(target.suffix.lower())
    if mime is None:
        return f"Error: unsupported image type {target.suffix!r} (supported: {', '.join(sorted(_MIME))})."
    if not target.is_file():
        return f"Error: {path!r} not found in /workspace."
    data = target.read_bytes()
    if len(data) > _MAX_BYTES:
        return f"Error: image is {len(data)} bytes; the limit is {_MAX_BYTES}."
    logger.info("[LoadImage] %s (%d bytes)", rel, len(data))
    return [
        {"type": "text", "text": f"Image {rel} loaded:"},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}},
    ]


@cache
def _supports_vision(model: str, base_url: str) -> bool:
    import ollama

    try:
        capabilities = ollama.Client(host=base_url).show(model).capabilities or []
    except Exception as exc:  # Ollama unreachable or model missing — degrade, don't crash
        logger.warning("[LoadImage] Could not read capabilities of %r: %s", model, exc)
        return False
    return "vision" in capabilities


def vision_tools() -> list:
    """[load_image] when the session's model can see images, else []. Ollama
    reports capabilities, so ask it; other providers have no uniform capability
    API — offer the tool and rely on the user having picked a multimodal model
    (the flagship API chat models all are)."""
    provider, model, _ = parse_spec(active_selection().model)
    if provider != "ollama":
        return [load_image]
    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    return [load_image] if _supports_vision(model, base_url) else []

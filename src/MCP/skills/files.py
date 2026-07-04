# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp"]
# ///
"""Structured file tools: read_file, write_file, list_dir.

Scoped to /workspace — the only writable mount and the only host↔agent surface.
Structured tools are more reliable for small models than shell one-liners. The
path check is a guardrail that keeps the agent working where its files are; the
sandbox itself is the security boundary."""

import os
from pathlib import Path

from mcp.server import FastMCP

_BASE = Path("/workspace")
_MAX_READ_CHARS = 10_000
_MAX_ENTRIES = 200


def _resolve(path: str) -> Path:
    """Resolve a tool path against /workspace, rejecting escapes."""
    joined = path if path.startswith("/") else f"{_BASE}/{path}"
    resolved = os.path.normpath(joined)
    if resolved != str(_BASE) and not resolved.startswith(f"{_BASE}/"):
        raise ValueError(f"path escapes /workspace: {path!r}")
    return Path(resolved)


def read_file(path: str, offset: int = 0, limit: int = 0) -> str:
    """Read a text file from /workspace. Output is capped at 10000 characters;
    for larger files pass offset (first line, 0-based) and limit (number of
    lines) to page through."""
    target = _resolve(path)
    if not target.is_file():
        return f"Error: {path!r} is not a file."
    lines = target.read_text(errors="replace").splitlines()
    text = "\n".join(lines[offset : offset + limit if limit else None])
    if len(text) > _MAX_READ_CHARS:
        text = (
            text[:_MAX_READ_CHARS]
            + f"\n... [truncated at {_MAX_READ_CHARS} characters; use offset/limit to read more]"
        )
    return text or "(empty)"


def write_file(path: str, content: str) -> str:
    """Write text to a file in /workspace, creating parent directories.
    Overwrites the file if it exists."""
    target = _resolve(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    return f"Wrote {len(content)} characters to {target}."


def list_dir(path: str = ".") -> str:
    """List a directory under /workspace. Directories end with '/'."""
    target = _resolve(path)
    if not target.is_dir():
        return f"Error: {path!r} is not a directory."
    entries = sorted(target.iterdir(), key=lambda p: p.name)
    if not entries:
        return "(empty)"
    shown = [
        f"{e.name}/" if e.is_dir() else f"{e.name} ({e.stat().st_size} bytes)"
        for e in entries[:_MAX_ENTRIES]
    ]
    if len(entries) > _MAX_ENTRIES:
        shown.append(f"... {len(entries) - _MAX_ENTRIES} more entries")
    return "\n".join(shown)


def register(mcp: FastMCP) -> None:
    mcp.tool()(read_file)
    mcp.tool()(write_file)
    mcp.tool()(list_dir)

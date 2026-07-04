# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp", "pypdf"]
# ///
"""PDF text extraction. Declares pypdf in its PEP 723 header, so it gets its
own uv env and server process automatically — the base skill group never sees
the dependency. The containment helper is duplicated from files.py on purpose:
each skill is a self-contained drop-in file."""

import os
from pathlib import Path

from mcp.server import FastMCP

_BASE = Path("/workspace")
_MAX_CHARS = 10_000


def _resolve(path: str) -> Path:
    """Resolve a tool path against /workspace, rejecting escapes."""
    joined = path if path.startswith("/") else f"{_BASE}/{path}"
    resolved = os.path.normpath(joined)
    if resolved != str(_BASE) and not resolved.startswith(f"{_BASE}/"):
        raise ValueError(f"path escapes /workspace: {path!r}")
    return Path(resolved)


def read_pdf(path: str, first_page: int = 1, last_page: int = 0) -> str:
    """Extract text from a PDF file in /workspace. Pages are 1-based;
    last_page 0 means through the end. Output is capped at 10000 characters;
    use first_page/last_page to page through long documents."""
    target = _resolve(path)
    if not target.is_file():
        return f"Error: {path!r} is not a file."
    from pypdf import PdfReader  # deferred: installed in this skill's env only

    reader = PdfReader(str(target))
    pages = reader.pages[first_page - 1 : last_page or None]
    if not pages:
        return f"Error: no pages in range {first_page}-{last_page or 'end'} (document has {len(reader.pages)})."
    chunks = [
        f"--- page {i} ---\n{page.extract_text() or '(no extractable text)'}"
        for i, page in enumerate(pages, start=first_page)
    ]
    text = "\n".join(chunks)
    if len(text) > _MAX_CHARS:
        text = (
            text[:_MAX_CHARS]
            + f"\n... [truncated at {_MAX_CHARS} characters; use first_page/last_page to read more]"
        )
    return text


def register(mcp: FastMCP) -> None:
    mcp.tool()(read_pdf)

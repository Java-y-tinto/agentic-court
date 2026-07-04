# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp"]
# ///
"""Core execution skill: run_python and run_shell.

Loaded by the group server (src/MCP/server.py) inside the sandbox container, so
subprocess here is already contained — no network, non-root, caps dropped."""

import subprocess

from mcp.server import FastMCP

_TIMEOUT = 30


def _run(cmd: list[str]) -> str:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # interleave, like a terminal would
            text=True,
            timeout=_TIMEOUT,
            cwd="/workspace",
        )
    except subprocess.TimeoutExpired:
        return f"Error: command timed out after {_TIMEOUT} seconds."
    output = (proc.stdout or "").strip()
    if proc.returncode != 0:
        return f"[exit code {proc.returncode}]\n{output}" if output else f"[exit code {proc.returncode}] no output"
    return output or "Command ran with no output."


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    def run_python(code: str) -> str:
        """Execute Python code inside the session sandbox. Use print() to produce output.
        Files written to /workspace are visible to the user; there is no network access."""
        return _run(["python3", "-c", code])

    @mcp.tool()
    def run_shell(command: str) -> str:
        """Execute a shell command inside the session sandbox. The working directory
        /workspace is shared with the user for inputs and outputs; there is no network access."""
        return _run(["/bin/sh", "-c", command])

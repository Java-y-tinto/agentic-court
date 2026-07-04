# Synchronous client for one MCP skill server running inside the sandbox
# container. The server is spawned with `docker exec -i` and spoken to over
# stdio, so skill code executes inside the gVisor container — never on the
# host. The MCP SDK is async-only and LangGraph nodes here are sync, so the
# session runs its event loop on a dedicated thread and exposes blocking calls.

import asyncio
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import Tool as MCPTool

from .logger import logger

_START_TIMEOUT = 30
# Generous ceiling over the 30s the execution skill enforces itself; this only
# catches a wedged server, not slow commands.
_CALL_TIMEOUT = 90


class MCPSession:
    def __init__(self, command: list[str]):
        self._params = StdioServerParameters(command=command[0], args=command[1:])
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="mcp-session", daemon=True)
        self._session: ClientSession | None = None
        self._ready = threading.Event()
        self._closing: asyncio.Event | None = None
        self._runner = None
        self._tools: list[MCPTool] | None = None

    def start(self) -> None:
        self._thread.start()
        self._runner = asyncio.run_coroutine_threadsafe(self._run(), self._loop)
        self._ready.wait(timeout=_START_TIMEOUT)
        if self._session is None:
            cause = self._runner.exception(timeout=5) if self._runner.done() else None
            raise RuntimeError("MCP server failed to start inside the sandbox") from cause

    async def _run(self) -> None:
        # One coroutine owns the whole session lifecycle: anyio scopes must be
        # entered and exited by the same task, so shutdown is signalled with an
        # event instead of cancelling from another thread.
        try:
            async with stdio_client(self._params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self._closing = asyncio.Event()
                    self._session = session
                    self._ready.set()
                    await self._closing.wait()
        finally:
            self._ready.set()  # unblock start() if startup failed

    def _call(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=_CALL_TIMEOUT)

    def tools(self) -> list[MCPTool]:
        """The server's tools, discovered once per session."""
        if self._tools is None:
            self._tools = self._call(self._session.list_tools()).tools
        return self._tools

    def call_tool(self, name: str, args: dict) -> str:
        result = self._call(self._session.call_tool(name, args))
        text = "\n".join(block.text for block in result.content if block.type == "text")
        if result.isError:
            return f"Error: {text or 'tool call failed'}"
        return text or "Tool returned no output."

    def stop(self) -> None:
        if self._session is not None and self._closing is not None:
            self._loop.call_soon_threadsafe(self._closing.set)
            try:
                self._runner.result(timeout=10)
            except Exception as exc:
                logger.warning("[MCP] Session shutdown error: %s", exc)
            self._session = None
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
        self._loop.close()

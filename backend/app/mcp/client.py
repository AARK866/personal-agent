
from contextlib import AsyncExitStack
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

class MCPHTTPClient:
    def __init__(self):
        self.stack = AsyncExitStack()
        self.session = None

    async def connect(self, endpoint: str, headers: dict | None = None):
        read_stream, write_stream, _ = await self.stack.enter_async_context(
            streamablehttp_client(endpoint, headers=headers or {})
        )
        self.session = await self.stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )
        await self.session.initialize()

    async def list_tools(self):
        if not self.session:
            raise RuntimeError("MCP client is not connected")
        return await self.session.list_tools()

    async def call_tool(self, name: str, arguments: dict):
        if not self.session:
            raise RuntimeError("MCP client is not connected")
        return await self.session.call_tool(name, arguments)

    async def close(self):
        await self.stack.aclose()

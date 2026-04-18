from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient

from scientific_presentation_generator.config.mcp_servers import MCP_SERVERS, MCPServerConfig


class MCPClientRegistry:
    """External MCP client registry."""

    def __init__(self, servers: dict[str, MCPServerConfig] | None = None) -> None:
        self.servers = servers or MCP_SERVERS
        self._clients: dict[str, MultiServerMCPClient] = {}

    def get_client(self, server_name: str) -> MultiServerMCPClient:
        if server_name not in self._clients:
            self._clients[server_name] = MultiServerMCPClient(
                {server_name: self._connection(server_name)}
            )
        return self._clients[server_name]

    async def get_tools(self, server_name: str) -> list[BaseTool]:
        return await self.get_client(server_name).get_tools(server_name=server_name)

    async def get_prompt(
        self,
        server_name: str,
        prompt_name: str,
        arguments: dict[str, Any] | None = None,
    ):
        return await self.get_client(server_name).get_prompt(
            server_name,
            prompt_name,
            arguments=arguments,
        )

    async def get_resources(self, server_name: str, uris: str | list[str] | None = None):
        return await self.get_client(server_name).get_resources(server_name, uris=uris)

    async def call_tool(self, server_name: str, tool_name: str, arguments: dict[str, Any]) -> Any:
        tools = await self.get_tools(server_name)
        for tool in tools:
            if tool.name == tool_name:
                return _normalize_tool_result(await tool.ainvoke(arguments))
        raise RuntimeError(
            f"MCP server '{server_name}' does not expose required tool '{tool_name}'. "
            f"Available tools: {', '.join(tool.name for tool in tools)}"
        )

    def _connection(self, server_name: str) -> dict[str, Any]:
        try:
            config = self.servers[server_name]
        except KeyError as exc:
            raise KeyError(f"Unknown MCP server: {server_name}") from exc
        connection = _to_connection(config)
        if connection is None:
            raise RuntimeError(
                f"Missing MCP server configuration for '{server_name}'. "
                "Set its URL in the environment."
            )
        return connection


def _to_connection(config: MCPServerConfig) -> dict[str, Any] | None:
    if config.url:
        return {"transport": "streamable_http", "url": config.url.rstrip("/")}
    return None


def _normalize_tool_result(result: Any) -> Any:
    if isinstance(result, list) and len(result) == 1:
        return _normalize_tool_result(result[0])
    if hasattr(result, "text") and isinstance(result.text, str):
        return _maybe_json(result.text)
    if (
        isinstance(result, dict)
        and result.get("type") == "text"
        and isinstance(result.get("text"), str)
    ):
        return _maybe_json(result["text"])
    if isinstance(result, dict) and isinstance(result.get("content"), list):
        content = result["content"]
        if len(content) == 1:
            return _normalize_tool_result(content[0])
    return result


def _maybe_json(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


client_registry = MCPClientRegistry()

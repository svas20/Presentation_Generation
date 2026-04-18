from __future__ import annotations

from dataclasses import dataclass

from scientific_presentation_generator.config.settings import settings


@dataclass(frozen=True)
class MCPServerConfig:
    name: str
    url: str | None = None


MCP_SERVERS = {
    "resources": MCPServerConfig(
        "resources",
        url=settings.mcp_resources_url,
    ),
    "prompt_context": MCPServerConfig(
        "prompt_context",
        url=settings.mcp_prompt_context_url,
    ),
    "presentation_tools": MCPServerConfig(
        "presentation_tools",
        url=settings.mcp_presentation_tools_url,
    ),
    "image_tools": MCPServerConfig(
        "image_tools",
        url=settings.mcp_image_tools_url,
    ),
    "avatar_video_tools": MCPServerConfig(
        "avatar_video_tools",
        url=settings.mcp_avatar_video_tools_url,
    ),
    "animation_video_tools": MCPServerConfig(
        "animation_video_tools",
        url=settings.mcp_animation_video_tools_url,
    ),
}

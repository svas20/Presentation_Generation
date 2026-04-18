from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    model_name: str = "gpt-5.4"
    openai_api_key: str | None = None
    tts_model_name: str = "gpt-4o-mini-tts"
    tts_voice: str = "alloy"
    artifact_output_dir: str = "/data/generated"
    keep_intermediate_outputs: bool = False
    mcp_resources_url: str | None = None
    mcp_prompt_context_url: str | None = None

    mcp_presentation_tools_url: str | None = None

    mcp_image_tools_url: str | None = None
    mcp_image_tools_output_dir: str = "/data/generated/.cache/images"
    mcp_image_tools_model: str = "gpt-image-1"
    mcp_image_tools_resolution: str = "1536x1024"

    mcp_avatar_video_tools_url: str | None = None
    mcp_animation_video_tools_url: str | None = None
    mcp_animation_video_workspace_dir: str = "/manim/temp"
    animation_video_quality: str = "medium_quality"
    log_file: str = "presentation_generation.log"


settings = Settings()

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from scientific_presentation_generator.config.settings import settings
from scientific_presentation_generator.mcp_layer.prompt_context import (
    build_image_generation_prompt,
)
from scientific_presentation_generator.mcp_layer.client import client_registry


async def generate_image_asset(
    project_id: str,
    title: str,
    visual_type: str,
    description: str,
    generation_prompt: str,
    source_uri: str | None = None,
    source_context: str | None = None,
    aspect_ratio: str = "16:9",
) -> str:
    prompt = await build_image_generation_prompt(
        project_id=project_id,
        title=title,
        visual_type=visual_type,
        description=description,
        generation_prompt=generation_prompt,
        source_uri=source_uri,
        source_context=source_context,
    )
    result = await client_registry.call_tool(
        "image_tools",
        "generate_image",
        {
            "prompt": prompt,
            "model": settings.mcp_image_tools_model,
            "resolution": settings.mcp_image_tools_resolution,
            "aspectRatio": aspect_ratio,
            "mode": "image",
            "outputDir": settings.mcp_image_tools_output_dir,
        },
    )
    return _extract_image_path(result)


def _extract_image_path(result: Any) -> str:
    if isinstance(result, list):
        for item in result:
            try:
                return _extract_image_path(item)
            except RuntimeError:
                continue
        raise RuntimeError(f"image_tools returned no usable image result: {result!r}")

    if isinstance(result, str):
        if result.startswith("file://"):
            return _file_uri_to_path(result)
        if result.startswith("image://"):
            return result
        path = Path(result)
        if path.exists():
            return str(path)
        raise RuntimeError(f"image_tools returned an unsupported image result: {result!r}")

    if isinstance(result, dict):
        if result.get("type") == "file" and isinstance(result.get("url"), str):
            return result["url"]
        if result.get("type") == "text" and isinstance(result.get("text"), str):
            try:
                return _extract_image_path(json.loads(result["text"]))
            except (json.JSONDecodeError, RuntimeError):
                pass
        resource = result.get("resource")
        if isinstance(resource, dict) and isinstance(resource.get("uri"), str):
            return _file_uri_to_path(resource["uri"])
        saved_files = result.get("savedFiles")
        if isinstance(saved_files, list) and saved_files and isinstance(saved_files[0], str):
            return saved_files[0]
        for key in (
            "uri",
            "url",
            "path",
            "filePath",
            "imagePath",
            "outputPath",
        ):
            value = result.get(key)
            if isinstance(value, str):
                return _file_uri_to_path(value) if value.startswith("file://") else value

    raise RuntimeError(f"image_tools returned an unsupported image result: {result!r}")


def _file_uri_to_path(uri: str) -> str:
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        return uri
    return unquote(parsed.path)

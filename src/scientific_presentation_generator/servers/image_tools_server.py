from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path
from uuid import uuid4

from mcp.server.fastmcp import FastMCP
from openai import OpenAI


def generate_image(
    prompt: str,
    model: str = "gpt-image-1",
    resolution: str = "1536x1024",
    aspectRatio: str = "16:9",
    mode: str = "image",
    outputDir: str = "/var/lib/presentation_generation/generated-images",
) -> dict[str, list[str]]:
    del aspectRatio, mode
    output_dir = Path(outputDir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{uuid4().hex}.png"

    client = OpenAI()
    image = client.images.generate(
        model=model,
        prompt=prompt,
        size=_size(resolution),
    )
    encoded = image.data[0].b64_json
    if not encoded:
        raise RuntimeError("Image service returned no image data.")
    output_path.write_bytes(base64.b64decode(encoded))
    return {"savedFiles": [str(output_path)]}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the image tools MCP server.")
    parser.add_argument("--host", default=os.getenv("MCP_IMAGE_TOOLS_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MCP_IMAGE_TOOLS_PORT", "8001")))
    args = parser.parse_args()

    mcp = FastMCP(
        "scientific-presentation-image-tools",
        host=args.host,
        port=args.port,
        streamable_http_path="/mcp",
    )
    mcp.tool()(generate_image)
    mcp.run(transport="streamable-http")


def _size(resolution: str) -> str:
    values = {
        "square": "1024x1024",
        "landscape": "1536x1024",
        "portrait": "1024x1536",
        "2k": "1536x1024",
        "4k": "1536x1024",
    }
    normalized = resolution.lower()
    if "x" in normalized:
        return normalized
    return values.get(normalized, "1536x1024")


if __name__ == "__main__":
    main()

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin
from urllib.request import Request, urlopen
from uuid import uuid4

from mcp.server.fastmcp import FastMCP


def render_avatar(avatarPath: str, audioPath: str, transcript: str | None = None) -> dict[str, str]:
    base_url = os.environ["AVATAR_RENDERER_URL"].rstrip("/")
    output_dir = Path(os.getenv("AVATAR_VIDEO_OUTPUT_DIR", "/var/lib/presentation_generation/generated-videos"))
    output_dir.mkdir(parents=True, exist_ok=True)

    job = _http_json(
        "POST",
        f"{base_url}/render",
        {
            "avatarPath": avatarPath,
            "audioPath": audioPath,
            "transcript": transcript,
        },
    )
    if not isinstance(job, dict) or not isinstance(job.get("statusUrl"), str):
        raise RuntimeError(f"Avatar renderer returned an unsupported job response: {job!r}")

    status_url = urljoin(f"{base_url}/", job["statusUrl"].lstrip("/"))
    output_path = output_dir / f"{uuid4().hex}_avatar.mp4"
    _poll_video(status_url, output_path)
    return {"uri": str(output_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the avatar tools MCP server.")
    parser.add_argument("--host", default=os.getenv("MCP_AVATAR_VIDEO_TOOLS_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MCP_AVATAR_VIDEO_TOOLS_PORT", "8003")))
    args = parser.parse_args()

    mcp = FastMCP(
        "scientific-presentation-avatar-tools",
        host=args.host,
        port=args.port,
        streamable_http_path="/mcp",
    )
    mcp.tool()(render_avatar)
    mcp.run(transport="streamable-http")


def _http_json(method: str, url: str, payload: dict[str, Any]) -> Any:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def _poll_video(status_url: str, output_path: Path) -> None:
    for _ in range(180):
        request = Request(status_url, method="GET")
        with urlopen(request, timeout=60) as response:
            content_type = response.headers.get("Content-Type", "")
            payload = response.read()
        if "video" in content_type:
            output_path.write_bytes(payload)
            return
        try:
            status = json.loads(payload.decode("utf-8"))
        except json.JSONDecodeError:
            status = {}
        state = str(status.get("state", "")).lower()
        if state in {"failed", "error"}:
            raise RuntimeError(f"Avatar render failed: {status!r}")
        time.sleep(2)
    raise TimeoutError("Avatar render did not complete before the timeout.")


if __name__ == "__main__":
    main()

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scientific_presentation_generator.schemas.research_summary import ResearchSummary
from scientific_presentation_generator.mcp_layer.client import client_registry


async def write_research_summary(project_id: str, summary: ResearchSummary) -> str:
    result = await client_registry.call_tool(
        "resources",
        "write_resource",
        {
            "project_id": project_id,
            "name": "research_summary.json",
            "content": summary.model_dump(),
        },
    )
    return _extract_uri(result)


async def read_research_summary(uri: str) -> dict:
    result = _unwrap_mcp_payload(
        await client_registry.call_tool("resources", "read_resource", {"uri": uri})
    )
    if isinstance(result, dict):
        return result
    raise TypeError(f"MCP read_resource returned unsupported payload: {type(result)!r}")


async def read_resource(uri: str) -> dict:
    result = _unwrap_mcp_payload(
        await client_registry.call_tool("resources", "read_resource", {"uri": uri})
    )
    if isinstance(result, dict):
        return result
    raise TypeError(f"MCP read_resource returned unsupported payload: {type(result)!r}")


async def write_resource(project_id: str, name: str, content: dict) -> str:
    result = await client_registry.call_tool(
        "resources",
        "write_resource",
        {"project_id": project_id, "name": name, "content": content},
    )
    return _extract_uri(result)


async def register_input_resource(project_id: str, resource: str | dict) -> dict:
    if isinstance(resource, str):
        resource = {"uri": resource, "name": None, "kind": None, "description": None}

    uri = resource["uri"]
    if _is_remote_resource(uri):
        return resource

    path = Path(uri).expanduser()
    arguments = {
        "project_id": project_id,
        "path": str(path),
        "name": resource.get("name") or path.name,
        "kind": resource.get("kind") or _infer_kind(path),
        "description": resource.get("description"),
    }
    try:
        result = _unwrap_mcp_payload(
            await client_registry.call_tool(
                "resources",
                "register_input_resource",
                arguments,
            )
        )
    except RuntimeError as exc:
        if "Missing MCP server configuration" not in str(exc):
            raise
        return _local_registered_resource(project_id, path, arguments)
    if isinstance(result, dict):
        return result
    raise TypeError(
        "MCP register_input_resource must return a resource dict with a URI. "
        f"Got {type(result)!r}."
    )


async def list_project_resources(project_id: str) -> list[str]:
    result = _unwrap_mcp_payload(
        await client_registry.call_tool(
            "resources",
            "list_project_resources",
            {"project_id": project_id},
        )
    )
    if isinstance(result, list):
        return result
    raise TypeError(f"MCP list_project_resources returned unsupported payload: {type(result)!r}")


def _extract_uri(result) -> str:
    result = _unwrap_mcp_payload(result)
    if isinstance(result, str):
        return result
    if isinstance(result, dict) and isinstance(result.get("uri"), str):
        return result["uri"]
    raise TypeError(f"MCP tool response must be a URI string or dict with 'uri'. Got {result!r}.")


def _is_remote_resource(uri: str) -> bool:
    return uri.startswith(("mcp://", "http://", "https://"))


def _infer_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".pdf", ".doc", ".docx", ".tex", ".md", ".txt"}:
        return "document"
    if suffix in {".csv", ".tsv", ".xlsx", ".json"}:
        return "dataset"
    if suffix in {".png", ".jpg", ".jpeg", ".svg", ".tif", ".tiff", ".webp"}:
        return "figure"
    if suffix in {".ppt", ".pptx", ".key"}:
        return "template"
    return "resource"


def _local_registered_resource(project_id: str, path: Path, arguments: dict) -> dict:
    return {
        "uri": f"mcp://resources/{project_id}/inputs/{path.name}",
        "name": arguments["name"],
        "kind": arguments["kind"],
        "description": arguments["description"],
        "source_path": str(path),
    }


def _unwrap_mcp_payload(result: Any) -> Any:
    if isinstance(result, list) and len(result) == 1:
        return _unwrap_mcp_payload(result[0])
    if (
        isinstance(result, dict)
        and result.get("type") == "text"
        and isinstance(result.get("text"), str)
    ):
        return _parse_json_text(result["text"])
    if hasattr(result, "text") and isinstance(result.text, str):
        return _parse_json_text(result.text)
    return result


def _parse_json_text(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text

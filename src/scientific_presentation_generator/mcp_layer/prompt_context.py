from __future__ import annotations

from typing import Any

from scientific_presentation_generator.mcp_layer.client import client_registry


async def build_research_user_prompt(
    project_id: str,
    conference_requirements: dict,
    input_resources: list[dict],
    source_documents: list[dict[str, Any]] | None = None,
) -> str:
    return await _build_prompt(
        "build_research_user_prompt",
        {
            "project_id": project_id,
            "conference_requirements": conference_requirements,
            "input_resources": input_resources,
            "source_documents": source_documents or [],
        },
    )


async def build_presentation_user_prompt(
    project_id: str,
    conference_requirements: dict,
    research_summary_uri: str,
    research_summary: dict,
) -> str:
    return await _build_prompt(
        "build_presentation_user_prompt",
        {
            "project_id": project_id,
            "conference_requirements": conference_requirements,
            "research_summary_uri": research_summary_uri,
            "research_summary": research_summary,
        },
    )


async def build_poster_user_prompt(
    project_id: str,
    conference_requirements: dict,
    research_summary_uri: str,
    research_summary: dict,
) -> str:
    return await _build_prompt(
        "build_poster_user_prompt",
        {
            "project_id": project_id,
            "conference_requirements": conference_requirements,
            "research_summary_uri": research_summary_uri,
            "research_summary": research_summary,
        },
    )


async def build_video_user_prompt(
    project_id: str,
    conference_requirements: dict,
    research_summary_uri: str,
    research_summary: dict,
) -> str:
    return await _build_prompt(
        "build_video_user_prompt",
        {
            "project_id": project_id,
            "conference_requirements": conference_requirements,
            "research_summary_uri": research_summary_uri,
            "research_summary": research_summary,
        },
    )


async def build_image_generation_prompt(
    project_id: str,
    title: str,
    visual_type: str,
    description: str,
    generation_prompt: str,
    source_uri: str | None,
    source_context: str | None,
) -> str:
    return await _build_prompt(
        "build_image_generation_prompt",
        {
            "project_id": project_id,
            "title": title,
            "visual_type": visual_type,
            "description": description,
            "generation_prompt": generation_prompt,
            "source_uri": source_uri,
            "source_context": source_context,
            "artifact_context": "conference_slide",
            "allowed_visual_types": [
                "image",
                "bar_chart",
                "pie_chart",
                "line_chart",
                "scatter_plot",
                "table",
                "workflow_diagram",
                "architecture_diagram",
                "process_diagram",
                "concept_diagram",
                "other",
            ],
        },
    )
async def _build_prompt(tool_name: str, arguments: dict[str, Any]) -> str:
    result = await client_registry.call_tool("prompt_context", tool_name, arguments)
    if isinstance(result, str):
        return result
    if isinstance(result, dict) and isinstance(result.get("prompt"), str):
        return result["prompt"]
    raise TypeError(
        "MCP prompt_context tools must return a prompt string or {'prompt': string}. "
        f"Got {result!r}."
    )

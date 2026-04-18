from __future__ import annotations

import argparse
import json
import os
from typing import Any

from mcp.server.fastmcp import FastMCP


def build_research_user_prompt(
    project_id: str,
    conference_requirements: dict[str, Any],
    input_resources: list[dict[str, Any]],
    source_documents: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    source_documents = source_documents or []
    return {
        "prompt": (
            "Create a structured scientific research summary for the project.\n\n"
            f"Project ID: {project_id}\n"
            f"Conference requirements: {_json(conference_requirements)}\n"
            f"Input resources: {_json(input_resources)}\n\n"
            f"Grounded source documents: {_json(source_documents)}\n\n"
            "Use every available input resource. The user may provide only a PDF, "
            "only notes, only figures, only datasets, or any mixture of files. Do "
            "not assume all resource types are present. Extract the title, authors, "
            "motivation, methods, key results, available figures, datasets, "
            "conclusion, limitations, and source_resource_uris when they are "
            "available. Use the grounded source documents as the primary evidence "
            "for paper scope and named topics. If a detail is not present in the "
            "inputs, keep it concise and do not invent unsupported specifics.\n\n"
            "If multiple distinct papers or documents are present, do not merge them "
            "into one fabricated paper. Summarize the collection faithfully. In that "
            "case, make the title clearly describe a collection, comparison, or "
            "project bundle, and add generation_notes that name the distinct source "
            "documents and explain the relationship only if the inputs support it."
        )
    }


def build_presentation_user_prompt(
    project_id: str,
    conference_requirements: dict[str, Any],
    research_summary_uri: str,
    research_summary: dict[str, Any],
) -> dict[str, str]:
    return {
        "prompt": (
            "Create the communication basis for a research presentation.\n\n"
            f"Project ID: {project_id}\n"
            f"Research summary URI: {research_summary_uri}\n"
            f"Research summary: {_json(research_summary)}\n"
            f"Conference requirements: {_json(conference_requirements)}\n\n"
            "Use the requested duration, audience, and slide format to shape a strong "
            "scientific talk. Focus on the research message, the audience's needs, "
            "the major sections of the story, and the kinds of visuals that will be "
            "needed later. When the later slide copy is written, generated visuals "
            "should be the default for content slides so the deck feels polished and "
            "presentation-ready rather than copied from the paper. Prefer a black-and-white "
            "presentation theme with high contrast and side-by-side slide composition, where "
            "the visual sits on one side and concise text sits on the other. Use kind='existing' "
            "only when the original source image is itself essential evidence for the "
            "slide. Otherwise use kind='generated' and use source figures/resources only "
            "as grounding context for charts, graphs, diagrams, workflow visuals, comparison "
            "visuals, tables, or concept visuals. Keep technical resource references in "
            "structured figure fields, not in audience-facing text."
        )
    }


def build_poster_user_prompt(
    project_id: str,
    conference_requirements: dict[str, Any],
    research_summary_uri: str,
    research_summary: dict[str, Any],
) -> dict[str, str]:
    return {
        "prompt": (
            "Create the complete research poster plan.\n\n"
            f"Project ID: {project_id}\n"
            f"Research summary URI: {research_summary_uri}\n"
            f"Research summary: {_json(research_summary)}\n"
            f"Conference requirements: {_json(conference_requirements)}\n\n"
            "Create a clean, high-impact scientific conference poster that is "
            "visually strong but still academically credible. Prefer 3 to 5 "
            "short, high-value sections. The first section must include one "
            "large generated hero visual spec with visual_type='image' or "
            "visual_type='concept_diagram'. That hero visual should communicate "
            "the topic clearly, with strong composition, clear scientific symbolism, "
            "and no text rendered inside the image. Use section "
            "names such as Big Idea, Why It Matters, Approach, Key Result, Impact, "
            "and Takeaway when they fit. Poster copy should be concise, factual, "
            "and readable from a distance. Poster visuals should be newly generated "
            "for the poster, not copied from source-paper figures. Use "
            "kind='generated' and use source_uri only as grounding context. Keep "
            "resource URIs in figure fields, not in poster section text."
        )
    }


def build_video_user_prompt(
    project_id: str,
    conference_requirements: dict[str, Any],
    research_summary_uri: str,
    research_summary: dict[str, Any],
) -> dict[str, str]:
    return {
        "prompt": (
            "Create the complete scientific video plan.\n\n"
            f"Project ID: {project_id}\n"
            f"Research summary URI: {research_summary_uri}\n"
            f"Research summary: {_json(research_summary)}\n"
            f"Conference requirements: {_json(conference_requirements)}\n\n"
            "Create a title, teleprompter script, and scene-by-scene narration plan "
            "for the requested video duration and narration style. Keep the script "
            "human-spoken and conference appropriate. Do not include internal MCP "
            "resource IDs, file paths, or tool instructions in the narration."
        )
    }


def build_image_generation_prompt(
    project_id: str,
    title: str,
    visual_type: str,
    description: str,
    generation_prompt: str,
    source_uri: str | None = None,
    source_context: str | None = None,
    artifact_context: str | None = None,
    allowed_visual_types: list[str] | None = None,
) -> dict[str, str]:
    return {
        "prompt": (
            "Create a publication-ready research visual.\n\n"
            f"Project ID: {project_id}\n"
            f"Title: {title}\n"
            f"Visual type: {visual_type}\n"
            f"Description: {description}\n"
            f"Generation request: {generation_prompt}\n"
            f"Source URI: {source_uri}\n"
            f"Source context: {source_context}\n"
            f"Artifact context: {artifact_context}\n"
            f"Allowed visual types: {allowed_visual_types}\n\n"
            "Use the requested visual type, such as bar chart, pie chart, line "
            "chart, scatter plot, table, workflow diagram, architecture diagram, "
            "process diagram, concept diagram, or image. Ground the visual in the "
            "source context when provided. Keep it clean, legible, and suitable for "
            "a research artifact. Do not add logos, watermarks, or "
            "unsupported data labels."
        )
    }
def main() -> None:
    parser = argparse.ArgumentParser(description="Run the prompt context MCP server.")
    parser.add_argument("--host", default=os.getenv("MCP_PROMPT_CONTEXT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MCP_PROMPT_CONTEXT_PORT", "7998")))
    args = parser.parse_args()

    mcp = FastMCP(
        "scientific-presentation-prompt-context",
        host=args.host,
        port=args.port,
        streamable_http_path="/mcp",
    )
    mcp.tool()(build_research_user_prompt)
    mcp.tool()(build_presentation_user_prompt)
    mcp.tool()(build_poster_user_prompt)
    mcp.tool()(build_video_user_prompt)
    mcp.tool()(build_image_generation_prompt)
    mcp.run(transport="streamable-http")


def _json(value: Any) -> str:
    return json.dumps(value, indent=2, default=str)


if __name__ == "__main__":
    main()

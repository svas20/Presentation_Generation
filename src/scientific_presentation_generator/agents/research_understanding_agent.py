from __future__ import annotations

from pathlib import Path

from scientific_presentation_generator.graph.state import ConferenceGraphState
from scientific_presentation_generator.llm import generate_structured_response
from scientific_presentation_generator.mcp_layer.prompt_context import build_research_user_prompt
from scientific_presentation_generator.mcp_layer.resources import read_resource, write_research_summary
from scientific_presentation_generator.prompts.research_understanding import (
    RESEARCH_UNDERSTANDING_PROMPT,
)
from scientific_presentation_generator.schemas.research_summary import ResearchSummary
from scientific_presentation_generator.utils.progress import log


async def research_understanding_node(state: ConferenceGraphState) -> dict:
    project_id = state["project_id"]
    requirements = state["conference_requirements"]
    resources = _collect_input_resources(state)

    try:
        log("Research Understanding Agent: collecting grounded source excerpts.")
        grounded_documents = await _collect_grounded_documents(resources)

        log("Research Understanding Agent: generating research summary with OpenAI.")
        summary = await _create_research_summary(
            project_id=project_id,
            resources=resources,
            requirements=requirements,
            grounded_documents=grounded_documents,
        )
        log("Research Understanding Agent: writing research_summary.json.")
        summary_uri = await write_research_summary(project_id, summary)
        log(f"Research Understanding Agent: created {summary_uri}.")
        return {"research_summary_uri": summary_uri}
    except Exception as exc:
        return {"errors": [f"Research Understanding Agent failed: {exc}"]}


async def _create_research_summary(
    project_id: str,
    resources: list[dict],
    requirements: dict,
    grounded_documents: list[dict],
) -> ResearchSummary:
    user_prompt = await build_research_user_prompt(
        project_id,
        conference_requirements=requirements,
        input_resources=resources,
        source_documents=grounded_documents,
    )
    return await generate_structured_response(
        ResearchSummary,
        RESEARCH_UNDERSTANDING_PROMPT,
        user_prompt,
    )


def _collect_input_resources(state: ConferenceGraphState) -> list[dict]:
    return state["input_resources"]


async def _collect_grounded_documents(resources: list[dict]) -> list[dict]:
    grounded_documents: list[dict] = []
    for resource in resources:
        document = await _grounded_document(resource)
        if document is None:
            continue
        grounded_documents.append(document)
    return grounded_documents


async def _grounded_document(resource: dict) -> dict | None:
    uri = str(resource.get("uri") or "")
    source_path = str(resource.get("source_path") or "")
    name = str(resource.get("name") or Path(source_path or uri).name or "resource")
    kind = str(resource.get("kind") or "")

    content: str | None = None
    if uri.startswith("mcp://"):
        try:
            payload = await read_resource(uri)
            content = _payload_content(payload)
        except Exception as exc:
            log(f"Research Understanding Agent: could not read {uri}: {exc}")

    if not content and source_path:
        content = _extract_local_content(Path(source_path))

    excerpt = _trim_excerpt(content)
    if not excerpt:
        return None

    return {
        "name": name,
        "uri": uri or source_path,
        "kind": kind,
        "excerpt": excerpt,
    }


def _payload_content(payload: object) -> str | None:
    if isinstance(payload, dict):
        content = payload.get("content")
        if isinstance(content, str):
            return content
    return None


def _extract_local_content(path: Path) -> str | None:
    if not path.exists():
        return None

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _extract_pdf_text(path)

    try:
        return path.read_text()
    except OSError:
        return None


def _extract_pdf_text(path: Path) -> str | None:
    try:
        from pypdf import PdfReader
    except ImportError:
        return None

    try:
        reader = PdfReader(str(path))
    except Exception:
        return None

    parts: list[str] = []
    for page in reader.pages[:4]:
        try:
            text = (page.extract_text() or "").strip()
        except Exception:
            text = ""
        if text:
            parts.append(text)
    if not parts:
        return None
    return "\n\n".join(parts)


def _trim_excerpt(content: str | None, limit: int = 6000) -> str | None:
    if not content:
        return None
    collapsed = " ".join(content.split())
    if not collapsed:
        return None
    return collapsed[:limit]

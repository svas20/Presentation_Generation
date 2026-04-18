from __future__ import annotations

from scientific_presentation_generator.agents.image_generation_agent import generate_image_asset
from scientific_presentation_generator.graph.state import ArtifactRef, ConferenceGraphState
from scientific_presentation_generator.llm import generate_structured_response
from scientific_presentation_generator.mcp_layer.prompt_context import build_presentation_user_prompt
from scientific_presentation_generator.mcp_layer.resources import read_resource, read_research_summary
from scientific_presentation_generator.mcp_layer.tools import PresentationTools, load_presentation_tools
from scientific_presentation_generator.prompts.presentation import (
    PRESENTATION_COPY_PROMPT,
    PRESENTATION_QA_PROMPT,
    PRESENTATION_STORYBOARD_PROMPT,
    PRESENTATION_STRATEGY_PROMPT,
)
from scientific_presentation_generator.schemas.presentation import (
    PresentationDraft,
    PresentationQAReview,
    PresentationStrategy,
    PresentationStoryboard,
)
from scientific_presentation_generator.schemas.figures import FigureSpec
from scientific_presentation_generator.utils.progress import log


async def presentation_node(state: ConferenceGraphState) -> dict:
    research_summary_uri = state.get("research_summary_uri")
    if not research_summary_uri:
        return {"errors": ["Presentation Agent skipped: missing research_summary_uri"]}

    try:
        log("Presentation Agent: loading presentation MCP tools.")
        tools = await load_presentation_tools()
        log("Presentation Agent: reading research summary.")
        summary = await read_research_summary(research_summary_uri)
        artifacts = await _create_presentation_artifacts(
            tools,
            summary,
            research_summary_uri,
            state,
        )
        return {"presentation_artifacts": artifacts}
    except Exception as exc:
        return {"errors": [f"Presentation Agent failed: {exc}"]}


async def _create_presentation_artifacts(
    tools: PresentationTools,
    summary: dict,
    research_summary_uri: str,
    state: ConferenceGraphState,
) -> list[ArtifactRef]:
    project_id = state["project_id"]
    requirements = state["conference_requirements"]
    base_prompt = await build_presentation_user_prompt(
        project_id,
        requirements,
        research_summary_uri,
        summary,
    )

    log("Presentation Agent: building presentation strategy.")
    strategy = await generate_structured_response(
        PresentationStrategy,
        PRESENTATION_STRATEGY_PROMPT,
        base_prompt,
    )

    log("Presentation Agent: storyboarding slides.")
    storyboard = await generate_structured_response(
        PresentationStoryboard,
        PRESENTATION_STORYBOARD_PROMPT,
        _storyboard_prompt(summary, requirements, strategy),
    )

    log("Presentation Agent: writing slide copy.")
    draft = await generate_structured_response(
        PresentationDraft,
        PRESENTATION_COPY_PROMPT,
        _copy_prompt(summary, strategy, storyboard, research_summary_uri),
    )

    log("Presentation Agent: polishing deck quality.")
    qa_review = await generate_structured_response(
        PresentationQAReview,
        PRESENTATION_QA_PROMPT,
        _qa_prompt(summary, strategy, storyboard, draft),
    )

    log(f"Presentation Agent: creating {len(qa_review.slides)} slide(s).")
    deck_ids: dict[str, str] = {}
    for target in requirements["presentation_targets"]:
        deck_ids[target] = await tools.create_deck(
            project_id=project_id,
            target=target,
            title=qa_review.title,
            template_uri=requirements.get("slide_template_uri"),
            slide_format=requirements["slide_format"],
        )

    for slide in qa_review.slides:
        figure_uris = await _resolve_figure_uris(
            project_id,
            slide.figures,
            summary,
            slide.title,
            slide.body_bullets,
        )
        for deck_id in deck_ids.values():
            await tools.add_slide(
                deck_id=deck_id,
                title=slide.title,
                body=slide.body_bullets,
                speaker_notes=slide.speaker_notes,
                figure_uris=figure_uris,
            )

    return [
        {"kind": target, "uri": await tools.save_deck(deck_id), "status": "created"}
        for target, deck_id in deck_ids.items()
    ]


def _storyboard_prompt(
    summary: dict,
    requirements: dict,
    strategy: PresentationStrategy,
) -> str:
    return (
        "Create a slide-by-slide storyboard for the scientific presentation.\n\n"
        f"{_format_research_context(summary)}\n"
        f"Audience: {requirements.get('audience', '')}\n"
        f"Duration minutes: {requirements.get('presentation_duration_minutes', '')}\n"
        f"Strategy: {strategy.model_dump()}\n\n"
        "Create an ordered storyboard with one clear idea per slide. Include a "
        "strong opening, a problem framing slide, approach/method slides, at least "
        "one results-oriented slide, and a conclusion or impact slide."
    )


def _copy_prompt(
    summary: dict,
    strategy: PresentationStrategy,
    storyboard: PresentationStoryboard,
    research_summary_uri: str,
) -> str:
    return (
        "Write the final slide draft for the storyboard.\n\n"
        f"{_format_research_context(summary, include_figures=True)}\n"
        f"Research summary URI: {research_summary_uri}\n"
        f"Strategy: {strategy.model_dump()}\n"
        f"Storyboard: {storyboard.model_dump()}\n\n"
        "Write like a real scientific slide deck, not a generic summary. Use tight slide "
        "titles, short bullets, and speaker notes that sound natural when presenting. "
        "For each slide, return concise bullets only when they materially help; some "
        "visual-first slides may use 0 to 2 bullets if the visual carries the point well. "
        "Always return useful speaker notes, and "
        "grounded figure specs. Favor a high-contrast black-and-white slide style and "
        "side-by-side composition with text on one side and the visual on the other. "
        "Prefer generated architecture, workflow, concept, chart, graph, or "
        "results visuals when they would explain the science more clearly than text."
    )


def _qa_prompt(
    summary: dict,
    strategy: PresentationStrategy,
    storyboard: PresentationStoryboard,
    draft: PresentationDraft,
) -> str:
    return (
        "Review and refine the scientific presentation draft.\n\n"
        f"{_format_research_context(summary, include_figures=False)}\n"
        f"Strategy: {strategy.model_dump()}\n"
        f"Storyboard: {storyboard.model_dump()}\n"
        f"Draft deck: {draft.model_dump()}\n\n"
        "Keep the same overall structure, but polish the wording specifically for slides. "
        "Avoid generic summary language. Remove crowded wording, repeated claims, and any "
        "unsupported or speculative phrasing. It is fine to reduce text further when the slide "
        "visual already carries the message. Prefer slides that feel presentation-ready from a "
        "distance, with concise text and visuals that can sit clearly beside the text."
    )


def _format_research_context(summary: dict, include_figures: bool = False) -> str:
    lines = [
        f"Paper title: {summary.get('title', '')}",
        f"Authors: {summary.get('authors', [])}",
        f"Motivation: {summary.get('motivation', '')}",
        f"Methods: {summary.get('methods', [])}",
        f"Key results: {summary.get('key_results', [])}",
        f"Conclusion: {summary.get('conclusion', '')}",
        f"Limitations: {summary.get('limitations', [])}",
        f"Datasets/applications: {summary.get('datasets', [])}",
        f"Generation notes: {summary.get('generation_notes', [])}",
    ]
    if include_figures:
        lines.append(f"Available figures: {summary.get('figures', [])}")
    return "\n".join(lines)


async def _resolve_figure_uris(
    project_id: str,
    figures: list[FigureSpec],
    summary: dict,
    slide_title: str,
    slide_body: list[str],
) -> list[str]:
    figure_uris: list[str] = []
    figures_to_use = _prefer_generated_figures(figures, summary, slide_title, slide_body)
    if not figures_to_use:
        fallback = _fallback_slide_figure(summary, slide_title, slide_body)
        if fallback is not None:
            figures_to_use.append(fallback)

    for figure in figures_to_use:
        if figure.kind == "existing" and figure.source_uri:
            figure_uris.append(figure.source_uri)
            continue
        try:
            figure_uris.append(
                await generate_image_asset(
                    project_id=project_id,
                    title=figure.title,
                    visual_type=figure.visual_type,
                    description=figure.description,
                    generation_prompt=figure.generation_prompt or figure.description,
                    source_uri=figure.source_uri,
                    source_context=await _source_context(figure.source_uri),
                )
            )
        except Exception as exc:
            log(f"Presentation Agent: skipped generated visual for '{slide_title}': {exc}")
    return figure_uris


def _prefer_generated_figures(
    figures: list[FigureSpec],
    summary: dict,
    slide_title: str,
    slide_body: list[str],
) -> list[FigureSpec]:
    preferred: list[FigureSpec] = []
    for figure in figures:
        if figure.kind != "existing":
            preferred.append(figure)
            continue
        preferred.append(_existing_figure_as_generated(figure, summary, slide_title, slide_body))
    return preferred


def _existing_figure_as_generated(
    figure: FigureSpec,
    summary: dict,
    slide_title: str,
    slide_body: list[str],
) -> FigureSpec:
    visual_type = figure.visual_type if figure.visual_type != "other" else _infer_slide_visual_type(slide_title, slide_body)
    return FigureSpec(
        kind="generated",
        title=figure.title or slide_title,
        visual_type=visual_type,
        description=(
            f"Presentation-ready visual for slide '{slide_title}', grounded in the source figure "
            f"'{figure.title}' and the slide points {slide_body[:3]}."
        ),
        source_uri=figure.source_uri,
        generation_prompt=(
            f"Create a clean, polished {visual_type.replace('_', ' ')} for a conference slide titled "
            f"'{slide_title}'. Use the source figure only as grounding context, not as an image to copy. "
            f"Reflect these slide points: {slide_body[:3]}. Re-express the science with stronger visual "
            "hierarchy, simplified structure, presentation-quality styling, and strong black-and-white readability."
        ),
    )


def _fallback_slide_figure(summary: dict, slide_title: str, slide_body: list[str]) -> FigureSpec | None:
    title_blob = slide_title.lower()
    if any(word in title_blob for word in ("title", "closing", "conclusion")) and not slide_body:
        return None

    visual_type = _infer_slide_visual_type(slide_title, slide_body)
    description = (
        f"Scientific visual for slide '{slide_title}'. Use the slide points {slide_body[:3]} and "
        f"ground the visual in the source summary methods {summary.get('methods', [])} or "
        f"key results {summary.get('key_results', [])} where relevant."
    )
    source_uri = None
    source_uris = summary.get("source_resource_uris", [])
    if isinstance(source_uris, list) and source_uris:
        source_uri = str(source_uris[0])
    return FigureSpec(
        kind="generated",
        title=slide_title,
        visual_type=visual_type,
        description=description,
        source_uri=source_uri,
        generation_prompt=(
            f"Create a polished conference-slide {visual_type.replace('_', ' ')} for a scientific presentation slide "
            f"titled '{slide_title}'. Use these slide points: {slide_body[:3]}. The visual should be "
            "diagrammatic, scientifically grounded, visually attractive, and directly tied to the paper rather "
            "than decorative. Do not mimic a pasted paper figure; redesign it for slide readability and strong "
            "high-contrast presentation use."
        ),
    )


def _infer_slide_visual_type(slide_title: str, slide_body: list[str]) -> str:
    blob = " ".join([slide_title, *slide_body]).lower()
    if any(word in blob for word in ("compare", "versus", "trade-off", "tradeoff", "family", "taxonomy")):
        return "table"
    if any(word in blob for word in ("architecture", "system", "pipeline", "workflow", "stage")):
        return "architecture_diagram"
    if any(word in blob for word in ("result", "benchmark", "evaluation", "performance", "gain")):
        return "bar_chart"
    if any(word in blob for word in ("process", "flow", "conditioning", "alignment")):
        return "workflow_diagram"
    return "concept_diagram"


async def _source_context(source_uri: str | None) -> str | None:
    if not source_uri:
        return None
    try:
        resource = await read_resource(source_uri)
    except Exception:
        return f"Source resource: {source_uri}"
    return str(resource)[:4000]

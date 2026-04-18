from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from scientific_presentation_generator.schemas.figures import FigureSpec


class PresentationStrategy(BaseModel):
    title: str
    audience_focus: str
    core_takeaway: str
    section_flow: list[str] = Field(default_factory=list)
    recommended_slide_count: int = Field(default=8, ge=5, le=14)


class StoryboardSlide(BaseModel):
    slide_type: Literal[
        "title",
        "problem",
        "approach",
        "architecture",
        "results",
        "comparison",
        "impact",
        "conclusion",
        "section",
        "custom",
    ] = "custom"
    title: str
    purpose: str
    key_takeaway: str
    speaker_intent: str
    visual_goal: str


class PresentationStoryboard(BaseModel):
    title: str
    slides: list[StoryboardSlide] = Field(default_factory=list)


class SlideDraft(BaseModel):
    title: str
    body_bullets: list[str] = Field(default_factory=list)
    speaker_notes: str
    figures: list[FigureSpec] = Field(
        default_factory=list,
        description=(
            "Existing or newly generated visuals that should be embedded into this "
            "slide after the copy draft is created."
        ),
    )


class PresentationDraft(BaseModel):
    title: str
    slides: list[SlideDraft] = Field(default_factory=list)


class PresentationQAReview(BaseModel):
    title: str
    slides: list[SlideDraft] = Field(default_factory=list)

from __future__ import annotations

from pydantic import BaseModel, Field

from scientific_presentation_generator.schemas.figures import FigureSpec


class PosterSection(BaseModel):
    section_name: str
    text: str
    figures: list[FigureSpec] = Field(
        default_factory=list,
        description=(
            "Existing or newly generated visuals that should be embedded into this "
            "poster section after the plan is created."
        ),
    )


class PosterPlan(BaseModel):
    title: str
    sections: list[PosterSection] = Field(default_factory=list)


class PosterCopySection(BaseModel):
    section_name: str
    text: str


class PosterCopy(BaseModel):
    title: str
    spotlight: str
    sections: list[PosterCopySection] = Field(default_factory=list)
    takeaway: str

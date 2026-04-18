from __future__ import annotations

from pydantic import BaseModel, Field


class ResearchFigure(BaseModel):
    title: str = ""
    description: str = ""
    source_uri: str = ""


class ResearchSummary(BaseModel):
    project_id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    motivation: str
    methods: list[str] = Field(default_factory=list)
    key_results: list[str] = Field(default_factory=list)
    figures: list[ResearchFigure] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    conclusion: str
    limitations: list[str] = Field(default_factory=list)
    source_resource_uris: list[str] = Field(default_factory=list)
    generation_notes: list[str] = Field(default_factory=list)

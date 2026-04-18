from __future__ import annotations

from pydantic import BaseModel, Field


class VideoScene(BaseModel):
    scene_title: str
    narration: str
    visual_cues: list[str] = Field(default_factory=list)
    estimated_seconds: int


class VideoPlan(BaseModel):
    title: str
    teleprompter_script: str
    scenes: list[VideoScene] = Field(default_factory=list)


class VideoCodePlan(BaseModel):
    scene_name: str
    python_code: str

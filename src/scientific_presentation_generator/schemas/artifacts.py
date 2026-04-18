from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class Artifact(BaseModel):
    kind: str
    uri: str
    status: str
    metadata: dict[str, Any] = Field(default_factory=dict)

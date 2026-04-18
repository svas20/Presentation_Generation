from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ConferenceRequest(BaseModel):
    project_id: str
    input_directory: str | None = Field(
        default="./inputs",
        description="Folder where the user can dump any available research files.",
    )
    input_resource_uris: list[str] = Field(
        default_factory=list,
        description=(
            "Optional extra resource locators. Each item can be a local file path, "
            "HTTP URL, or MCP URI."
        ),
    )
    conference_requirements: dict[str, Any] = Field(default_factory=dict)

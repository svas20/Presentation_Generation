from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class FigureSpec(BaseModel):
    kind: Literal["existing", "generated"] = Field(
        description=(
            "Use 'existing' when the figure is already available in MCP resources. "
            "Use 'generated' when the application should create the visual before "
            "placing it in the artifact."
        )
    )
    title: str
    visual_type: Literal[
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
    ] = Field(
        default="other",
        description="The kind of visual the agent should use or generate.",
    )
    description: str
    source_uri: str | None = Field(
        default=None,
        description=(
            "Existing MCP resource URI for kind='existing', or source paper/data URI "
            "that should guide a generated chart, diagram, or image."
        ),
    )
    generation_prompt: str | None = Field(
        default=None,
        description=(
            "Instructions for the agent's image/chart generation endpoint when kind "
            "is 'generated'. Mention whether the visual should be a chart, diagram, "
            "workflow, table, or image."
        ),
    )

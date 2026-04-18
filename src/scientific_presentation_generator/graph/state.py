from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class ArtifactRef(TypedDict, total=False):
    kind: str
    uri: str
    status: str
    metadata: dict[str, Any]


class ConferenceGraphState(TypedDict, total=False):
    project_id: str
    input_resources: list[dict[str, Any]]
    conference_requirements: dict[str, Any]

    research_summary_uri: str

    presentation_artifacts: Annotated[list[ArtifactRef], operator.add]
    poster_artifacts: Annotated[list[ArtifactRef], operator.add]
    video_artifacts: Annotated[list[ArtifactRef], operator.add]
    errors: Annotated[list[str], operator.add]

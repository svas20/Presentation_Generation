from __future__ import annotations

import asyncio
import argparse
import json
from pathlib import Path

from scientific_presentation_generator.utils.logging import setup_logging

setup_logging()

from scientific_presentation_generator.graph.conference_graph import build_conference_graph
from scientific_presentation_generator.graph.state import ConferenceGraphState
from scientific_presentation_generator.mcp_layer.resources import register_input_resource
from scientific_presentation_generator.schemas.conference_request import ConferenceRequest
from scientific_presentation_generator.utils.paths import cleanup_intermediate_outputs, publish_public_artifacts
from scientific_presentation_generator.utils.progress import log


async def load_state(request_path: Path) -> ConferenceGraphState:
    log(f"Loading request: {request_path}")
    request = ConferenceRequest.model_validate_json(request_path.read_text())
    state = request.model_dump()
    project_id = state["project_id"]
    input_paths = _collect_input_paths(
        request_path=request_path,
        input_directory=state.pop("input_directory", None),
        input_resource_uris=state.pop("input_resource_uris", []),
    )
    log(f"Discovered {len(input_paths)} input file(s)/resource(s).")
    resources = [
        await register_input_resource(project_id, uri)
        for uri in input_paths
    ]
    log(f"Registered {len(resources)} input resource(s).")
    state["input_resources"] = resources
    return state


async def run_graph(state: ConferenceGraphState) -> ConferenceGraphState:
    log("Starting LangGraph pipeline.")
    graph = build_conference_graph()
    result = await graph.ainvoke(state)
    log("LangGraph pipeline finished.")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True, help="Path to a conference request JSON file.")
    args = parser.parse_args()

    try:
        state = asyncio.run(load_state(Path(args.request)))
        result = asyncio.run(run_graph(state))
        result = publish_public_artifacts(result)
        print(json.dumps(result, indent=2))
    finally:
        cleanup_intermediate_outputs()


def _collect_input_paths(
    request_path: Path,
    input_directory: str | None,
    input_resource_uris: list[str],
) -> list[str]:
    paths = list(input_resource_uris)
    if input_directory:
        directory = _resolve_request_relative_path(request_path, input_directory)
        if directory.exists():
            paths.extend(
                str(path)
                for path in sorted(directory.rglob("*"))
                if path.is_file() and not path.name.startswith(".")
            )
    return _dedupe(paths)


def _resolve_request_relative_path(request_path: Path, value: str) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    return request_path.parent.joinpath(path).resolve()


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    deduped = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        deduped.append(value)
    return deduped

if __name__ == "__main__":
    main()

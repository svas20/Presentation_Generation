from __future__ import annotations

from pathlib import Path
import shutil
from uuid import uuid4
from typing import Any

from scientific_presentation_generator.config.settings import settings


def artifact_path(*parts: str, filename: str) -> Path:
    root = _artifact_root()
    path = root.joinpath(".cache", *parts)
    path.mkdir(parents=True, exist_ok=True)
    return path / filename


def unique_artifact_path(*parts: str, project_id: str, suffix: str) -> Path:
    safe_project = project_id.replace(" ", "_")
    return artifact_path(*parts, filename=f"{safe_project}_{uuid4().hex}{suffix}")


def publish_latest_artifact(source: str | Path, latest_name: str) -> str:
    source_path = Path(source)
    root = _artifact_root()
    root.mkdir(parents=True, exist_ok=True)
    latest_path = root / f"{latest_name}{source_path.suffix}"
    if source_path.resolve() == latest_path.resolve():
        return str(latest_path)
    shutil.copy2(source_path, latest_path)
    return str(latest_path)


def cleanup_intermediate_outputs() -> None:
    if settings.keep_intermediate_outputs:
        return
    cache_dir = _artifact_root() / ".cache"
    if cache_dir.exists():
        shutil.rmtree(cache_dir)


def publish_public_artifacts(result: dict[str, Any]) -> dict[str, Any]:
    published = dict(result)
    published["presentation_artifacts"] = _publish_artifact_group(
        result.get("presentation_artifacts", []),
        {
            "powerpoint": "latest_presentation",
            "pptx": "latest_presentation",
            "google_slides": "latest_presentation",
            "slides": "latest_presentation",
        },
    )
    published["poster_artifacts"] = _publish_artifact_group(
        result.get("poster_artifacts", []),
        {
            "poster": "latest_poster",
            "poster_render": "latest_poster",
        },
    )
    published["video_artifacts"] = _publish_artifact_group(
        result.get("video_artifacts", []),
        {
            "talk_script": "latest_talk_script",
            "video_script": "latest_talk_script",
            "animation_video": "latest_animation_video",
            "avatar_video": "latest_avatar_video",
        },
    )
    return published


def _publish_artifact_group(artifacts: list[dict[str, Any]], kind_to_latest: dict[str, str]) -> list[dict[str, Any]]:
    published: list[dict[str, Any]] = []
    seen_kinds: set[str] = set()
    for artifact in artifacts:
        kind = str(artifact.get("kind", ""))
        latest_name = kind_to_latest.get(kind)
        if not latest_name or kind in seen_kinds:
            continue
        uri = str(artifact.get("uri", ""))
        if not uri:
            continue
        source_path = Path(uri)
        if not source_path.exists():
            latest_path = _latest_path_for_name(latest_name)
            if latest_path is None or not latest_path.exists():
                continue
            final_uri = str(latest_path)
        else:
            final_uri = publish_latest_artifact(source_path, latest_name)
        updated = dict(artifact)
        updated["uri"] = final_uri
        if kind == "video_script":
            updated["kind"] = "talk_script"
        elif kind in {"poster_render", "google_slides", "slides"}:
            updated["kind"] = "poster" if kind == "poster_render" else "powerpoint"
        published.append(updated)
        seen_kinds.add(updated["kind"])
    return published


def _latest_path_for_name(latest_name: str) -> Path | None:
    root = _artifact_root()
    matches = sorted(root.glob(f"{latest_name}.*"))
    return matches[0] if matches else None


def _artifact_root() -> Path:
    configured = Path(settings.artifact_output_dir)
    if configured.is_absolute() and str(configured).startswith("/data/") and not configured.exists():
        return Path.cwd() / "outputs"
    return configured

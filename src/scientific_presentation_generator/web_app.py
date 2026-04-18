from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import uvicorn
from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from scientific_presentation_generator.agents.poster_agent import poster_node
from scientific_presentation_generator.agents.presentation_agent import presentation_node
from scientific_presentation_generator.agents.research_understanding_agent import (
    research_understanding_node,
)
from scientific_presentation_generator.agents.video_agent import video_node
from scientific_presentation_generator.config.settings import settings
from scientific_presentation_generator.main import load_state
from scientific_presentation_generator.utils.paths import publish_public_artifacts


RUN_STATE_FILE = "run_state.json"
RUN_TASKS: dict[str, asyncio.Task[Any]] = {}
RUN_SEMAPHORE = asyncio.Semaphore(max(1, int(os.getenv("WEB_MAX_CONCURRENT_RUNS", "1"))))
STAGE_ORDER = ["summary", "presentation", "poster", "video"]
STAGE_LABELS = {
    "summary": "Research summary",
    "presentation": "Presentation",
    "poster": "Poster",
    "video": "Video",
}
STAGE_TYPICAL_SECONDS = {
    "summary": 75,
    "presentation": 150,
    "poster": 105,
    "video": 300,
}


def _artifact_root() -> Path:
    configured = os.getenv("WEB_ARTIFACT_ROOT") or settings.artifact_output_dir
    root = Path(configured)
    try:
        root.mkdir(parents=True, exist_ok=True)
        return root
    except OSError:
        fallback = Path.cwd() / "outputs"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def _request_root() -> Path:
    configured = os.getenv("WEB_REQUEST_ROOT")
    root = Path(configured) if configured else _artifact_root() / "ui_runs"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(value: str) -> str:
    cleaned = "".join(char.lower() if char.isalnum() else "-" for char in value.strip())
    collapsed = "-".join(part for part in cleaned.split("-") if part)
    return collapsed or f"project-{uuid4().hex[:8]}"


def _as_int(value: object, default: int) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return default


def _run_state_path(session_dir: Path) -> Path:
    return session_dir / RUN_STATE_FILE


def _write_run_state(session_dir: Path, payload: dict[str, Any]) -> None:
    _run_state_path(session_dir).write_text(json.dumps(payload, indent=2, sort_keys=True))


def _read_run_state(session_dir: Path) -> dict[str, Any]:
    return json.loads(_run_state_path(session_dir).read_text())


def _stage_payload() -> dict[str, dict[str, Any]]:
    return {
        key: {
            "label": STAGE_LABELS[key],
            "status": "waiting",
            "message": "Waiting to start.",
            "started_at": None,
            "finished_at": None,
            "estimated_remaining_seconds": STAGE_TYPICAL_SECONDS[key],
        }
        for key in STAGE_ORDER
    }


def _estimate_remaining(stage_key: str, started_at: str | None, finished_at: str | None, status: str) -> int | None:
    if status == "done":
        return 0
    if status == "failed":
        return None
    typical = STAGE_TYPICAL_SECONDS.get(stage_key)
    if typical is None:
        return None
    if not started_at:
        return typical
    try:
        started = datetime.fromisoformat(started_at)
    except ValueError:
        return typical
    if finished_at:
        return 0
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    return max(int(typical - elapsed), 15)


def _format_eta(seconds: int | None) -> str:
    if seconds is None:
        return "Time estimate unavailable"
    if seconds <= 0:
        return "Done"
    minutes, remainder = divmod(seconds, 60)
    if minutes <= 0:
        return f"About {remainder} sec left"
    if remainder == 0:
        return f"About {minutes} min left"
    return f"About {minutes} min {remainder} sec left"


def _update_stage(
    session_dir: Path,
    stage_key: str,
    *,
    status: str,
    message: str,
) -> dict[str, Any]:
    record = _read_run_state(session_dir)
    stages = record.setdefault("stages", _stage_payload())
    stage = stages.setdefault(
        stage_key,
        {
            "label": STAGE_LABELS.get(stage_key, stage_key.title()),
            "status": "waiting",
            "message": "Waiting to start.",
            "started_at": None,
            "finished_at": None,
            "estimated_remaining_seconds": None,
        },
    )
    now = _now_iso()
    stage["status"] = status
    stage["message"] = message
    if status == "running" and not stage.get("started_at"):
        stage["started_at"] = now
    if status in {"done", "failed"}:
        if not stage.get("started_at"):
            stage["started_at"] = now
        stage["finished_at"] = now
    stage["estimated_remaining_seconds"] = _estimate_remaining(
        stage_key,
        stage.get("started_at"),
        stage.get("finished_at"),
        status,
    )
    record["updated_at"] = now
    _write_run_state(session_dir, record)
    return record


def _refresh_stage_estimates(record: dict[str, Any]) -> dict[str, Any]:
    stages = record.get("stages") or {}
    for stage_key, stage in stages.items():
        stage["estimated_remaining_seconds"] = _estimate_remaining(
            stage_key,
            stage.get("started_at"),
            stage.get("finished_at"),
            stage.get("status", "waiting"),
        )
    return stages


def _find_session_dir(run_id: str) -> Path | None:
    root = _request_root()
    for candidate in sorted(root.glob(f"*_{run_id}")):
        state_path = _run_state_path(candidate)
        if state_path.exists():
            return candidate
    return None


def _load_run(run_id: str) -> dict[str, Any] | None:
    session_dir = _find_session_dir(run_id)
    if session_dir is None:
        return None
    return _read_run_state(session_dir)


def _list_runs(limit: int = 12) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    for state_path in _request_root().glob(f"*/{RUN_STATE_FILE}"):
        try:
            runs.append(json.loads(state_path.read_text()))
        except json.JSONDecodeError:
            continue
    runs.sort(key=lambda item: item.get("updated_at") or item.get("created_at") or "", reverse=True)
    return runs[:limit]


def _artifact_url(path: Path) -> str | None:
    try:
        rel = path.resolve().relative_to(_artifact_root().resolve())
    except ValueError:
        return None
    return f"/artifacts/{quote(rel.as_posix(), safe='/')}"


def _artifact_payload(path: Path, label: str) -> dict[str, str] | None:
    if not path.exists():
        return None
    url = _artifact_url(path)
    if not url:
        return None
    return {
        "label": label,
        "name": path.name,
        "url": url,
        "kind": path.suffix.lower(),
    }


def _artifact_payload_from_uri(uri: str, label: str) -> dict[str, str] | None:
    if not uri:
        return None
    path = Path(uri)
    if not path.exists():
        return None
    return _artifact_payload(path, label)


def _run_artifact_summary(result: dict[str, Any]) -> dict[str, dict[str, str] | None]:
    presentation = next(
        (
            _artifact_payload_from_uri(str(item.get("uri") or ""), "PowerPoint deck")
            for item in result.get("presentation_artifacts", [])
            if str(item.get("kind") or "").lower() in {"powerpoint", "pptx", "slides", "google_slides"}
        ),
        None,
    )
    poster = next(
        (
            _artifact_payload_from_uri(str(item.get("uri") or ""), "Poster")
            for item in result.get("poster_artifacts", [])
            if str(item.get("kind") or "").lower() in {"poster", "poster_render"}
        ),
        None,
    )
    script = next(
        (
            _artifact_payload_from_uri(str(item.get("uri") or ""), "Talk script")
            for item in result.get("video_artifacts", [])
            if str(item.get("kind") or "").lower() in {"talk_script", "video_script"}
        ),
        None,
    )
    video = next(
        (
            _artifact_payload_from_uri(str(item.get("uri") or ""), "Animation video")
            for item in result.get("video_artifacts", [])
            if str(item.get("kind") or "").lower() in {"animation_video", "avatar_video"}
        ),
        None,
    )
    return {
        "presentation": presentation,
        "poster": poster,
        "script": script,
        "video": video,
    }


def _public_run(record: dict[str, Any]) -> dict[str, Any]:
    summary = record.get("artifact_summary")
    if summary is None and isinstance(record.get("result"), dict):
        summary = _run_artifact_summary(record["result"])
    stages = _refresh_stage_estimates(record)
    status = record.get("status")
    if status == "queued":
        status_message = "Run accepted. Waiting for the background worker to start."
    elif status == "running":
        status_message = "Run is processing in the background. Artifacts will appear here as soon as they are ready."
    elif status == "succeeded":
        status_message = "Run finished successfully."
    elif status == "failed":
        status_message = "Run failed. Check the error details below."
    else:
        status_message = "Ready."
    return {
        "run_id": record.get("run_id"),
        "project_id": record.get("project_id"),
        "status": record.get("status"),
        "status_message": status_message,
        "created_at": record.get("created_at"),
        "started_at": record.get("started_at"),
        "finished_at": record.get("finished_at"),
        "updated_at": record.get("updated_at"),
        "submitted_files": record.get("submitted_files", []),
        "errors": record.get("errors", []),
        "stages": stages,
        "artifact_summary": summary or {
            "presentation": None,
            "poster": None,
            "script": None,
            "video": None,
        },
    }


async def homepage(_: Request) -> HTMLResponse:
    return HTMLResponse(_INDEX_HTML)


async def healthcheck(_: Request) -> JSONResponse:
    return JSONResponse(
        {
            "status": "ok",
            "artifact_root": str(_artifact_root()),
            "request_root": str(_request_root()),
            "max_concurrent_runs": getattr(RUN_SEMAPHORE, "_value", 1),
        }
    )


async def latest_artifacts(_: Request) -> JSONResponse:
    latest = next(
        (
            run
            for run in _list_runs(limit=30)
            if run.get("status") == "succeeded"
        ),
        None,
    )
    if latest is None:
        return JSONResponse({"run": None})
    return JSONResponse({"run": _public_run(latest)})


async def list_runs(_: Request) -> JSONResponse:
    return JSONResponse({"runs": [_public_run(item) for item in _list_runs()]})


async def get_run(request: Request) -> JSONResponse:
    run_id = request.path_params["run_id"]
    record = _load_run(run_id)
    if record is None:
        return JSONResponse({"errors": [f"Run {run_id} was not found."]}, status_code=404)
    return JSONResponse(_public_run(record))


async def create_run(request: Request) -> JSONResponse:
    form = await request.form()
    project_id = _slug(str(form.get("project_id") or f"project-{uuid4().hex[:8]}"))
    run_id = uuid4().hex[:12]
    session_dir = _request_root() / f"{project_id}_{run_id}"
    inputs_dir = session_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)

    uploads = [value for _, value in form.multi_items() if isinstance(value, UploadFile)]
    saved_files: list[str] = []
    for upload in uploads:
        if not upload.filename:
            continue
        target = inputs_dir / Path(upload.filename).name
        target.write_bytes(await upload.read())
        saved_files.append(str(target))

    if not saved_files:
        return JSONResponse({"errors": ["Please upload at least one research file."]}, status_code=400)

    conference_requirements = {
        "conference_name": str(form.get("conference_name") or "Conference"),
        "audience": str(form.get("audience") or "Machine learning researchers"),
        "presentation_duration_minutes": _as_int(form.get("presentation_duration_minutes"), 10),
        "presentation_targets": ["powerpoint"],
        "slide_format": str(form.get("slide_format") or "16:9"),
        "poster_size": str(form.get("poster_size") or "48x36"),
        "poster_orientation": str(form.get("poster_orientation") or "landscape"),
        "video_duration_minutes": _as_int(form.get("video_duration_minutes"), 5),
        "narration_style": str(form.get("narration_style") or "clear scientific narration"),
        "avatar_required": False,
    }
    request_payload = {
        "project_id": project_id,
        "input_directory": str(inputs_dir),
        "conference_requirements": conference_requirements,
    }
    request_path = session_dir / "conference_request.json"
    request_path.write_text(json.dumps(request_payload, indent=2))

    record = {
        "run_id": run_id,
        "project_id": project_id,
        "status": "queued",
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "submitted_files": [Path(path).name for path in saved_files],
        "errors": [],
        "stages": _stage_payload(),
        "artifact_summary": {
            "presentation": None,
            "poster": None,
            "script": None,
            "video": None,
        },
        "request_path": str(request_path),
        "session_dir": str(session_dir),
    }
    _write_run_state(session_dir, record)

    RUN_TASKS[run_id] = asyncio.create_task(_execute_run(run_id, session_dir, request_path))
    return JSONResponse(_public_run(record), status_code=202)


async def _execute_run(run_id: str, session_dir: Path, request_path: Path) -> None:
    try:
        async with RUN_SEMAPHORE:
            record = _read_run_state(session_dir)
            record["status"] = "running"
            record["started_at"] = _now_iso()
            record["updated_at"] = _now_iso()
            _write_run_state(session_dir, record)

            state = await load_state(request_path)
            _update_stage(
                session_dir,
                "summary",
                status="running",
                message="Reading uploaded files and generating the research summary.",
            )
            summary_update = await research_understanding_node(state)
            state.update(summary_update)
            if summary_update.get("errors"):
                _update_stage(
                    session_dir,
                    "summary",
                    status="failed",
                    message="Research summary failed.",
                )
            else:
                _update_stage(
                    session_dir,
                    "summary",
                    status="done",
                    message="Research summary is ready.",
                )

            pending_stages = {
                "presentation": "Waiting for the summary to finish.",
                "poster": "Waiting for the summary to finish.",
                "video": "Waiting for the summary to finish.",
            }
            for stage_key, message in pending_stages.items():
                _update_stage(session_dir, stage_key, status="waiting", message=message)

            async def run_stage(stage_key: str, message: str, runner):
                _update_stage(session_dir, stage_key, status="running", message=message)
                update = await runner(state)
                state.update(update)
                if update.get("errors"):
                    _update_stage(
                        session_dir,
                        stage_key,
                        status="failed",
                        message=f"{STAGE_LABELS[stage_key]} failed.",
                    )
                else:
                    _update_stage(
                        session_dir,
                        stage_key,
                        status="done",
                        message=f"{STAGE_LABELS[stage_key]} is ready.",
                    )
                return update

            await asyncio.gather(
                run_stage("presentation", "Creating the slide deck and figures.", presentation_node),
                run_stage("poster", "Designing the poster layout and copy.", poster_node),
                run_stage("video", "Writing the script and rendering the video.", video_node),
            )
            result = state
            publish_public_artifacts(result)

            record = _read_run_state(session_dir)
            record["status"] = "succeeded"
            record["updated_at"] = _now_iso()
            record["finished_at"] = _now_iso()
            record["errors"] = result.get("errors", [])
            record["result"] = result
            record["artifact_summary"] = _run_artifact_summary(result)
            _write_run_state(session_dir, record)
    except Exception as exc:
        record = _read_run_state(session_dir)
        record["status"] = "failed"
        record["updated_at"] = _now_iso()
        record["finished_at"] = _now_iso()
        record["errors"] = [str(exc)]
        _write_run_state(session_dir, record)
    finally:
        RUN_TASKS.pop(run_id, None)


app = Starlette(
    debug=False,
    routes=[
        Route("/", homepage),
        Route("/healthz", healthcheck),
        Route("/api/run", create_run, methods=["POST"]),
        Route("/api/runs", list_runs, methods=["GET"]),
        Route("/api/runs", create_run, methods=["POST"]),
        Route("/api/runs/{run_id:str}", get_run),
        Route("/api/latest", latest_artifacts),
        Mount("/artifacts", app=StaticFiles(directory=str(_artifact_root())), name="artifacts"),
    ],
)


def main() -> None:
    uvicorn.run(
        "scientific_presentation_generator.web_app:app",
        host=os.getenv("WEB_HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", os.getenv("WEB_PORT", "8088"))),
        reload=False,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )


_INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Longevity InTime</title>
  <style>
    :root {
      --bg: #edf4ff;
      --panel: #ffffff;
      --line: #c9dafb;
      --line-strong: #9dbaf6;
      --text: #183a75;
      --muted: #5e79ad;
      --primary: #4385f5;
      --primary-strong: #2b6be0;
      --soft: #f7faff;
      --success: #138a52;
      --warning: #a26a00;
      --error: #b53333;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, ui-sans-serif, system-ui, sans-serif;
      color: var(--text);
      background:
        radial-gradient(circle at top left, rgba(67,133,245,.12), transparent 28%),
        radial-gradient(circle at right top, rgba(67,133,245,.10), transparent 24%),
        var(--bg);
    }
    .shell {
      max-width: 1360px;
      margin: 0 auto;
      padding: 24px 20px 36px;
    }
    .topbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 16px;
      margin-bottom: 20px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 14px;
    }
    .brand-mark {
      width: 82px;
      height: 46px;
      border-radius: 8px;
      overflow: hidden;
      background: #fff;
      border: 1px solid rgba(67,133,245,.18);
    }
    .brand-copy h1 {
      margin: 0 0 4px;
      font-size: 28px;
      line-height: 1;
    }
    .brand-copy p {
      margin: 0;
      color: var(--muted);
      font-size: 14px;
    }
    .status-pill {
      border: 1px solid var(--line);
      background: rgba(255,255,255,.9);
      border-radius: 8px;
      padding: 9px 12px;
      color: var(--muted);
      font-size: 13px;
      min-width: 220px;
      text-align: center;
    }
    .workspace {
      display: grid;
      grid-template-columns: minmax(340px, 420px) minmax(0, 1fr);
      gap: 18px;
    }
    .panel {
      background: rgba(255,255,255,.94);
      border: 1px solid rgba(67,133,245,.14);
      border-radius: 8px;
      padding: 18px;
      box-shadow: 0 18px 40px rgba(67,133,245,.08);
    }
    .panel h2 {
      margin: 0 0 6px;
      font-size: 18px;
    }
    .lead {
      margin: 0 0 16px;
      color: var(--muted);
      font-size: 14px;
    }
    form {
      display: grid;
      gap: 14px;
    }
    .field-row {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
    }
    label {
      display: grid;
      gap: 6px;
      font-size: 13px;
      color: var(--muted);
    }
    input, select, textarea, button {
      font: inherit;
    }
    input, select, textarea {
      width: 100%;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--soft);
      color: var(--text);
      padding: 12px;
      outline: none;
    }
    textarea { min-height: 78px; resize: vertical; }
    .dropzone {
      display: grid;
      gap: 8px;
      min-height: 160px;
      align-content: center;
      text-align: center;
      background: linear-gradient(135deg, rgba(67,133,245,.05), rgba(67,133,245,.12));
      border: 1px dashed rgba(67,133,245,.34);
      border-radius: 8px;
      padding: 18px;
    }
    .dropzone strong { font-size: 16px; }
    .dropzone p {
      margin: 0;
      color: var(--muted);
      font-size: 13px;
    }
    .button-row {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }
    button, .button-link {
      border-radius: 8px;
      padding: 12px 14px;
      cursor: pointer;
      text-decoration: none;
    }
    .primary {
      border: none;
      background: linear-gradient(135deg, var(--primary), #74a5ff);
      color: #fff;
      font-weight: 700;
    }
    .secondary {
      border: 1px solid var(--line);
      background: #fff;
      color: var(--primary-strong);
    }
    .right {
      display: grid;
      gap: 18px;
    }
    .hero {
      display: grid;
      grid-template-columns: 1fr;
      gap: 16px;
    }
    .hero-stage {
      min-height: 380px;
      border-radius: 8px;
      border: 1px solid rgba(67,133,245,.14);
      background: linear-gradient(180deg, #ffffff, #f4f8ff);
      overflow: hidden;
      display: grid;
      place-items: center;
    }
    .hero-stage img, .hero-stage video {
      width: 100%;
      height: 100%;
      object-fit: contain;
      display: block;
      background: #fff;
    }
    .hero-empty {
      width: 100%;
      height: 100%;
      display: grid;
      place-items: center;
      padding: 24px;
    }
    .brand-card {
      width: 100%;
      max-width: 460px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
      padding: 22px;
      display: grid;
      gap: 16px;
    }
    .brand-card h3 {
      margin: 0;
      font-size: 24px;
    }
    .brand-card p {
      margin: 0;
      color: var(--muted);
      font-size: 15px;
      line-height: 1.5;
    }
    .metric {
      border: 1px solid rgba(67,133,245,.14);
      border-radius: 8px;
      background: var(--soft);
      padding: 12px;
    }
    .metric h3 {
      margin: 0 0 4px;
      font-size: 13px;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: .02em;
    }
    .metric p {
      margin: 0;
      font-size: 15px;
    }
    .artifact-grid {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 12px;
    }
    .stage-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }
    .artifact-tile {
      min-height: 128px;
      border: 1px solid rgba(67,133,245,.14);
      border-radius: 8px;
      background: var(--soft);
      padding: 12px;
      display: grid;
      gap: 8px;
      align-content: start;
    }
    .artifact-tile h3 {
      margin: 0;
      font-size: 14px;
    }
    .artifact-tile p {
      margin: 0;
      color: var(--muted);
      font-size: 13px;
      line-height: 1.45;
      word-break: normal;
      overflow-wrap: anywhere;
    }
    .progress-overview {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 14px;
    }
    .stage-card {
      min-height: 172px;
      border: 1px solid rgba(67,133,245,.14);
      border-radius: 8px;
      background: linear-gradient(180deg, #ffffff, #f7faff);
      padding: 16px;
      display: grid;
      gap: 10px;
      align-content: start;
    }
    .stage-card-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
    }
    .stage-card h3 {
      margin: 0;
      font-size: 21px;
      line-height: 1.1;
    }
    .stage-message {
      margin: 0;
      min-height: 44px;
      color: var(--muted);
      font-size: 15px;
      line-height: 1.45;
    }
    .stage-meta {
      display: grid;
      gap: 6px;
      margin-top: auto;
      font-size: 13px;
      color: var(--muted);
    }
    .stage-meta strong {
      color: var(--text);
    }
    .stage-badge {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 88px;
      padding: 6px 10px;
      border-radius: 999px;
      border: 1px solid var(--line);
      background: #fff;
      font-size: 11px;
      font-weight: 700;
      letter-spacing: .02em;
      text-transform: uppercase;
    }
    .stage-badge.waiting, .stage-badge.queued {
      color: var(--muted);
    }
    .stage-badge.running {
      color: var(--warning);
    }
    .stage-badge.done, .stage-badge.succeeded {
      color: var(--success);
    }
    .stage-badge.failed {
      color: var(--error);
    }
    .artifact-link {
      color: var(--primary);
      text-decoration: none;
      font-weight: 700;
      font-size: 13px;
    }
    .log-box, .runs-box {
      border: 1px solid rgba(67,133,245,.14);
      border-radius: 8px;
      background: var(--soft);
      padding: 12px;
    }
    .log-box {
      min-height: 132px;
      white-space: pre-wrap;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12px;
      color: var(--muted);
    }
    .log-shell {
      margin-top: 14px;
      border-top: 1px solid rgba(67,133,245,.12);
      padding-top: 14px;
    }
    .log-shell summary {
      cursor: pointer;
      font-size: 13px;
      font-weight: 700;
      color: var(--primary-strong);
      list-style: none;
    }
    .log-shell summary::-webkit-details-marker {
      display: none;
    }
    .log-shell summary::after {
      content: "Show technical details";
    }
    .log-shell[open] summary::after {
      content: "Hide technical details";
    }
    .log-shell .log-box {
      margin-top: 12px;
    }
    .runs-box {
      display: grid;
      gap: 10px;
    }
    .run-item {
      border: 1px solid rgba(67,133,245,.12);
      border-radius: 8px;
      background: #fff;
      padding: 10px 12px;
      display: grid;
      gap: 4px;
    }
    .run-head {
      display: flex;
      justify-content: space-between;
      gap: 10px;
      align-items: baseline;
    }
    .run-id {
      font-size: 13px;
      font-weight: 700;
    }
    .run-meta {
      font-size: 12px;
      color: var(--muted);
    }
    .badge {
      font-size: 11px;
      font-weight: 700;
      border-radius: 999px;
      padding: 4px 8px;
      border: 1px solid var(--line);
      background: #fff;
      text-transform: uppercase;
    }
    .badge.running, .badge.queued { color: var(--warning); }
    .badge.succeeded { color: var(--success); }
    .badge.failed { color: var(--error); }
    .files-box {
      display: none;
      padding: 10px 12px;
      border-radius: 8px;
      border: 1px solid var(--line);
      background: var(--soft);
      font-size: 13px;
      color: var(--text);
      line-height: 1.5;
    }
    @media (max-width: 1040px) {
      .workspace, .hero, .artifact-grid, .stage-grid, .field-row, .progress-overview {
        grid-template-columns: 1fr;
      }
    }
  </style>
</head>
<body>
  <div class="shell">
    <div class="topbar">
      <div class="brand">
        <div class="brand-mark">
          <svg viewBox="0 0 150 82" aria-label="Longevity InTime symbol" role="img">
            <rect x="0" y="0" width="150" height="82" rx="10" fill="#ffffff"/>
            <g fill="none" stroke="#4385f5" stroke-width="3.2" stroke-linecap="round">
              <path d="M17 41c0-18 15-33 33-33" />
              <path d="M17 41c0 18 15 33 33 33" />
              <path d="M24 41c0-14 12-26 26-26" />
              <path d="M24 41c0 14 12 26 26 26" />
              <path d="M31 41c0-10 9-19 19-19" />
              <path d="M31 41c0 10 9 19 19 19" />
              <path d="M132 41c0-18-15-33-33-33" />
              <path d="M132 41c0 18-15 33-33 33" />
              <path d="M125 41c0-14-12-26-26-26" />
              <path d="M125 41c0 14-12 26-26 26" />
              <path d="M118 41c0-10-9-19-19-19" />
              <path d="M118 41c0 10 9 19 19 19" />
              <path d="M70 29c4 4 6 8 8 12" />
              <path d="M80 41c2 4 4 8 8 12" />
            </g>
            <g fill="#4385f5">
              <circle cx="50" cy="23" r="4.5"/>
              <rect x="45.5" y="29" width="9" height="18" rx="4.5"/>
              <rect x="42.5" y="32" width="4" height="13" rx="2"/>
              <rect x="53.5" y="32" width="4" height="13" rx="2"/>
              <rect x="46" y="46" width="3.8" height="14" rx="1.9"/>
              <rect x="50.2" y="46" width="3.8" height="14" rx="1.9"/>
              <path d="M101 28c4-6 14-6 18 0c4 6 0 12-5 16l-10 8l-10-8c-5-4-9-10-5-16c4-6 14-6 18 0z"/>
            </g>
          </svg>
        </div>
        <div class="brand-copy">
          <h1>Longevity InTime</h1>
          <p>Cloud-safe presentation generation with queued runs, per-run artifacts, and cleaner output tracking.</p>
        </div>
      </div>
      <div class="status-pill" id="statusPill">Ready to start a new run</div>
    </div>

    <div class="workspace">
      <section class="panel">
        <h2>Start Run</h2>
        <p class="lead">Upload your source material once. The backend creates a run immediately, then processes it in the background.</p>
        <form id="runForm" method="post" action="/api/runs" enctype="multipart/form-data">
          <div class="field-row">
            <label>Project ID
              <input name="project_id" value="demo-run">
            </label>
            <label>Conference Name
              <input name="conference_name" value="Longevity InTime Review">
            </label>
          </div>
          <label>Audience
            <textarea name="audience">Longevity researchers, clinicians, investors, and AI product partners</textarea>
          </label>
          <div class="field-row">
            <label>Slides (minutes)
              <input type="number" name="presentation_duration_minutes" value="10" min="3" max="30">
            </label>
            <label>Video (minutes)
              <input type="number" name="video_duration_minutes" value="5" min="1" max="20">
            </label>
          </div>
          <div class="field-row">
            <label>Slide Format
              <select name="slide_format">
                <option selected>16:9</option>
              </select>
            </label>
            <label>Poster Size
              <input name="poster_size" value="48x36">
            </label>
          </div>
          <div class="field-row">
            <label>Poster Orientation
              <select name="poster_orientation">
                <option selected>landscape</option>
                <option>portrait</option>
              </select>
            </label>
            <label>Narration Style
              <input name="narration_style" value="clear scientific narration">
            </label>
          </div>
          <div class="dropzone" id="dropzone">
            <input id="fileInput" type="file" name="files" multiple accept=".pdf,.docx,.pptx,.png,.jpg,.jpeg,.txt,.md" style="display:none">
            <strong>Upload research files</strong>
            <p>PDFs, figures, notes, screenshots, or source docs that should ground the output.</p>
            <label for="fileInput" class="secondary">Choose files</label>
          </div>
          <div class="files-box" id="fileList"></div>
          <div class="button-row">
            <button class="primary" type="submit">Create Run</button>
            <button class="secondary" type="button" id="refreshLatest">Load latest completed run</button>
            <button class="secondary" type="button" id="refreshRuns">Refresh run list</button>
          </div>
        </form>
      </section>

      <section class="right">
        <section class="panel">
          <div class="hero">
            <div class="hero-stage" id="heroPreview">
              <div class="hero-empty">
                <div class="brand-card">
                  <h3>Presentation runs without blocking the browser</h3>
                  <p>The UI now creates a run ID immediately, polls background status, and keeps artifacts tied to that run instead of flattening everything into one shared latest file.</p>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section class="panel">
          <h2>Artifacts</h2>
          <p class="lead">Each card opens the artifact produced by the selected run.</p>
          <div class="artifact-grid">
            <div class="artifact-tile">
              <h3>PowerPoint Deck</h3>
              <p id="deckStatus">No deck yet.</p>
              <a class="artifact-link" id="deckLink" hidden>Open deck</a>
            </div>
            <div class="artifact-tile">
              <h3>Poster</h3>
              <p id="posterStatus">No poster yet.</p>
              <a class="artifact-link" id="posterLink" hidden>Open poster</a>
            </div>
            <div class="artifact-tile">
              <h3>Talk Script</h3>
              <p id="scriptStatus">No script yet.</p>
              <a class="artifact-link" id="scriptLink" hidden>Open script</a>
            </div>
            <div class="artifact-tile">
              <h3>Video</h3>
              <p id="videoStatus">No video yet.</p>
              <a class="artifact-link" id="videoLink" hidden>Open video</a>
            </div>
          </div>
        </section>

        <section class="panel">
          <h2>Run Progress</h2>
          <p class="lead">Queued and running jobs update here without refreshing the page.</p>
          <div class="progress-overview">
            <div class="metric">
              <h3>Current Run</h3>
              <p id="progressRun">No run selected</p>
            </div>
            <div class="metric">
              <h3>Status</h3>
              <p id="progressStatus">Waiting</p>
            </div>
            <div class="metric">
              <h3>Uploaded Files</h3>
              <p id="progressFiles">No files yet</p>
            </div>
          </div>
          <div class="stage-grid" id="stageGrid"></div>
          <details class="log-shell">
            <summary aria-label="Toggle technical details"></summary>
            <div class="log-box" id="runLog">No run started yet.</div>
          </details>
        </section>

        <section class="panel">
          <h2>Recent Runs</h2>
          <p class="lead">Pick any recent run to inspect its status and artifacts.</p>
          <div class="runs-box" id="runsList">Loading runs...</div>
        </section>
      </section>
    </div>
  </div>

  <script>
    const form = document.getElementById('runForm');
    const input = document.getElementById('fileInput');
    const dropzone = document.getElementById('dropzone');
    const fileList = document.getElementById('fileList');
    const refreshLatest = document.getElementById('refreshLatest');
    const refreshRuns = document.getElementById('refreshRuns');
    const statusPill = document.getElementById('statusPill');
    const runLog = document.getElementById('runLog');
    const runsList = document.getElementById('runsList');
    const progressRun = document.getElementById('progressRun');
    const progressStatus = document.getElementById('progressStatus');
    const progressFiles = document.getElementById('progressFiles');
    const stageGrid = document.getElementById('stageGrid');
    let selectedRunId = null;
    let pollHandle = null;

    function syncFiles(files) {
      const items = Array.from(files || []);
      fileList.innerHTML = '';
      if (!items.length) {
        fileList.style.display = 'none';
        return;
      }
      fileList.style.display = 'block';
      const header = document.createElement('div');
      header.style.fontWeight = '700';
      header.style.marginBottom = '6px';
      header.textContent = items.length + ' file' + (items.length > 1 ? 's' : '') + ' ready to upload:';
      fileList.appendChild(header);
      items.forEach(file => {
        const row = document.createElement('div');
        row.textContent = '• ' + file.name;
        fileList.appendChild(row);
      });
    }

    input.addEventListener('change', () => syncFiles(input.files));

    ['dragenter', 'dragover'].forEach(name => {
      dropzone.addEventListener(name, event => {
        event.preventDefault();
        dropzone.style.borderColor = 'rgba(67,133,245,.72)';
      });
    });
    ['dragleave', 'drop'].forEach(name => {
      dropzone.addEventListener(name, event => {
        event.preventDefault();
        dropzone.style.borderColor = 'rgba(67,133,245,.34)';
      });
    });
    dropzone.addEventListener('drop', event => {
      const transfer = new DataTransfer();
      Array.from(event.dataTransfer.files || []).forEach(file => transfer.items.add(file));
      input.files = transfer.files;
      syncFiles(input.files);
    });

    function setArtifact(id, artifact, emptyText) {
      const status = document.getElementById(id + 'Status');
      const link = document.getElementById(id + 'Link');
      if (!artifact) {
        status.textContent = emptyText;
        link.hidden = true;
        link.removeAttribute('href');
        return;
      }
      status.textContent = artifact.name;
      link.hidden = false;
      link.href = artifact.url;
      link.target = '_blank';
      link.rel = 'noreferrer';
      link.textContent = 'Open ' + artifact.label.toLowerCase();
    }

    function updateHero(summary) {
      const hero = document.getElementById('heroPreview');
      if (summary.poster) {
        hero.innerHTML = `<img src="${summary.poster.url}" alt="Poster preview">`;
        return;
      }
      if (summary.video) {
        hero.innerHTML = `<video src="${summary.video.url}" controls playsinline></video>`;
        return;
      }
      hero.innerHTML = `
        <div class="hero-empty">
          <div class="brand-card">
            <h3>Presentation runs without blocking the browser</h3>
            <p>The UI now creates a run ID immediately, polls background status, and keeps artifacts tied to that run instead of flattening everything into one shared latest file.</p>
          </div>
        </div>
      `;
    }

    function setStatusPill(status, runId) {
      const text = runId ? `Run ${runId} • ${status}` : status;
      statusPill.textContent = text;
    }

    function prettyStageName(key, fallback) {
      const labels = {
        summary: 'Summary',
        presentation: 'Presentation',
        poster: 'Poster',
        video: 'Video'
      };
      return labels[key] || fallback || key;
    }

    function prettyStageStatus(status) {
      const labels = {
        waiting: 'Waiting',
        queued: 'Queued',
        running: 'Running',
        done: 'Done',
        succeeded: 'Done',
        failed: 'Failed'
      };
      return labels[status] || status;
    }

    function prettyEta(stage) {
      const seconds = stage.estimated_remaining_seconds;
      if (stage.status === 'done' || stage.status === 'succeeded') return 'Done';
      if (stage.status === 'failed') return 'Needs attention';
      if (seconds == null) return 'Estimating...';
      if (seconds <= 0) return 'Done';
      if (seconds < 60) return '~1 min left';
      return '~' + Math.max(1, Math.ceil(seconds / 60)) + ' min left';
    }

    function renderStages(stages) {
      const order = ['summary', 'presentation', 'poster', 'video'];
      stageGrid.innerHTML = order.map(key => {
        const stage = (stages || {})[key] || { label: key, status: 'waiting', message: 'Waiting to start.', estimated_remaining_seconds: null };
        const label = prettyStageName(key, stage.label);
        const status = prettyStageStatus(stage.status || 'waiting');
        const eta = prettyEta(stage);
        return `
          <div class="stage-card">
            <div class="stage-card-head">
              <h3>${label}</h3>
              <span class="stage-badge ${(stage.status || 'waiting')}">${status}</span>
            </div>
            <p class="stage-message">${stage.message || 'Waiting to start.'}</p>
            <div class="stage-meta">
              <div><strong>Status:</strong> ${status}</div>
              <div><strong>Estimate:</strong> ${eta}</div>
            </div>
          </div>
        `;
      }).join('');
    }

    function formatRun(run) {
      const lines = [];
      lines.push('Run ID: ' + run.run_id);
      lines.push('Project: ' + run.project_id);
      lines.push('Status: ' + run.status);
      if (run.status_message) lines.push('Message: ' + run.status_message);
      if (run.created_at) lines.push('Created: ' + run.created_at);
      if (run.started_at) lines.push('Started: ' + run.started_at);
      if (run.finished_at) lines.push('Finished: ' + run.finished_at);
      if (run.submitted_files && run.submitted_files.length) {
        lines.push('Files: ' + run.submitted_files.join(', '));
      }
      if (run.errors && run.errors.length) {
        lines.push('');
        lines.push('Errors:');
        run.errors.forEach(error => lines.push('  • ' + error));
      }
      return lines.join('\\n');
    }

    function renderRun(run) {
      selectedRunId = run.run_id;
      progressRun.textContent = run.run_id;
      progressStatus.textContent = run.status_message || run.status;
      progressFiles.textContent = run.submitted_files && run.submitted_files.length ? run.submitted_files.join(', ') : 'No uploaded files';
      setStatusPill(run.status, run.run_id);
      runLog.textContent = formatRun(run);
      setArtifact('deck', run.artifact_summary.presentation, 'No deck yet.');
      setArtifact('poster', run.artifact_summary.poster, 'No poster yet.');
      setArtifact('script', run.artifact_summary.script, 'No script yet.');
      setArtifact('video', run.artifact_summary.video, 'No video yet.');
      renderStages(run.stages || {});
      updateHero(run.artifact_summary);
      if (run.status === 'queued' || run.status === 'running') {
        startPolling(run.run_id);
      } else {
        stopPolling();
      }
    }

    function badge(status) {
      return `<span class="badge ${status}">${status}</span>`;
    }

    async function loadRuns() {
      try {
        const response = await fetch('/api/runs');
        if (!response.ok) throw new Error('Unable to load runs.');
        const payload = await response.json();
        const runs = payload.runs || [];
        if (!runs.length) {
          runsList.textContent = 'No runs yet.';
          return;
        }
        runsList.innerHTML = runs.map(run => `
          <button class="run-item" type="button" data-run-id="${run.run_id}">
            <div class="run-head">
              <span class="run-id">${run.project_id}</span>
              ${badge(run.status)}
            </div>
            <div class="run-meta">Run ${run.run_id}</div>
            <div class="run-meta">${run.status_message || run.status}</div>
            <div class="run-meta">${(run.submitted_files || []).join(', ') || 'No files listed'}</div>
          </button>
        `).join('');
        runsList.querySelectorAll('[data-run-id]').forEach(button => {
          button.addEventListener('click', async () => {
            const run = await fetchRun(button.dataset.runId);
            if (run) renderRun(run);
          });
        });
      } catch (error) {
        runsList.textContent = error.message || 'Unable to load runs.';
      }
    }

    async function fetchRun(runId) {
      try {
        const response = await fetch('/api/runs/' + runId);
        if (!response.ok) return null;
        return await response.json();
      } catch (_) {
        return null;
      }
    }

    async function loadLatest() {
      try {
        const response = await fetch('/api/latest');
        if (!response.ok) return;
        const payload = await response.json();
        if (payload.run) {
          renderRun(payload.run);
        }
      } catch (_) {
      }
    }

    async function pollRun() {
      if (!selectedRunId) return;
      const run = await fetchRun(selectedRunId);
      if (!run) {
        setStatusPill('connection issue', selectedRunId);
        runLog.textContent = 'The browser could not refresh this run just now. Retrying automatically...';
        return;
      }
      renderRun(run);
      await loadRuns();
    }

    function startPolling(runId) {
      selectedRunId = runId;
      stopPolling();
      pollRun();
      pollHandle = window.setInterval(pollRun, 3000);
    }

    function stopPolling() {
      if (pollHandle) {
        window.clearInterval(pollHandle);
        pollHandle = null;
      }
    }

    form.addEventListener('submit', async event => {
      event.preventDefault();
      const data = new FormData(form);
      const submitButton = form.querySelector('button[type="submit"]');
      const files = Array.from(input.files || []);
      submitButton.disabled = true;
      setStatusPill('submitting', null);
      progressRun.textContent = 'Creating run...';
      progressStatus.textContent = 'Uploading files and creating the background job';
      progressFiles.textContent = files.length ? files.map(file => file.name).join(', ') : 'No uploaded files';
      runLog.textContent = 'Creating run...\\n\\nYour files are being uploaded now. As soon as the server returns a run ID, this panel will switch to queued or running status automatically.';
      try {
        const response = await fetch('/api/runs', { method: 'POST', body: data });
        const result = await response.json();
        if (!response.ok) {
          setStatusPill('submission failed', null);
          runLog.textContent = (result.errors || ['Submission failed.']).join('\\n');
          progressStatus.textContent = 'Submission failed';
          return;
        }
        renderRun(result);
        await loadRuns();
      } catch (error) {
        setStatusPill('submission failed', null);
        progressStatus.textContent = 'Submission failed';
        runLog.textContent = 'The browser could not reach the server while creating this run. Please try again.\\n\\n' + (error.message || '');
      } finally {
        submitButton.disabled = false;
      }
    });

    refreshLatest.addEventListener('click', loadLatest);
    refreshRuns.addEventListener('click', loadRuns);
    renderStages({});
    loadRuns().then(loadLatest);
  </script>
</body>
</html>
"""


if __name__ == "__main__":
    main()

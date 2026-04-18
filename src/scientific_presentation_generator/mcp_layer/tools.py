from __future__ import annotations

import asyncio
import json
from pathlib import Path
from uuid import uuid4
from typing import Any
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen

from scientific_presentation_generator.config.settings import settings
from scientific_presentation_generator.mcp_layer.client import client_registry
from scientific_presentation_generator.utils.paths import unique_artifact_path
from scientific_presentation_generator.utils.poster_template import render_template_poster


async def load_research_tools() -> list[Any]:
    return await client_registry.get_tools("resources")


class PresentationTools:
    def __init__(self) -> None:
        self._output_paths: dict[str, str] = {}
        self._targets: dict[str, str] = {}

    async def create_deck(
        self,
        project_id: str,
        target: str,
        title: str,
        template_uri: str | None,
        slide_format: str,
    ) -> str:
        result = await client_registry.call_tool(
            "presentation_tools",
            "create_deck",
            {
                "project_id": project_id,
                "target": target,
                "title": title,
                "template_uri": template_uri,
                "slide_format": slide_format,
            },
        )
        deck_id = _extract_id(result, ("deck_id", "presentation_id", "id"))
        self._targets[deck_id] = target
        self._output_paths[deck_id] = str(
            unique_artifact_path("presentations", project_id=project_id, suffix=f"_{_target_slug(target)}")
        )
        return deck_id

    async def add_slide(
        self,
        deck_id: str,
        title: str,
        body: list[str] | str,
        speaker_notes: str,
        figure_uris: list[str] | None = None,
    ) -> None:
        await client_registry.call_tool(
            "presentation_tools",
            "add_slide",
            {
                "deck_id": deck_id,
                "title": title,
                "body": body,
                "speaker_notes": speaker_notes,
                "figure_uris": figure_uris or [],
            },
        )

    async def save_deck(self, deck_id: str) -> str:
        output_path = self._output_paths[deck_id]
        result = await client_registry.call_tool(
            "presentation_tools",
            "save_deck",
            {
                "deck_id": deck_id,
                "target": self._targets[deck_id],
                "output_path": output_path,
            },
        )
        saved_path = _extract_uri(result, fallback=output_path)
        return saved_path


class PosterTools:
    def __init__(self) -> None:
        self._posters: dict[str, dict[str, Any]] = {}
        self._sections: dict[str, list[dict[str, Any]]] = {}
        self._section_counts: dict[str, int] = {}

    async def create_poster(
        self,
        project_id: str,
        title: str,
        template_uri: str | None,
        size: str,
        orientation: str,
    ) -> str:
        poster_id = f"{project_id}_{uuid4().hex}"
        self._posters[poster_id] = {
            "project_id": project_id,
            "title": title,
            "template_uri": template_uri,
            "size": size,
            "orientation": orientation,
        }
        self._sections[poster_id] = []
        self._section_counts[poster_id] = 0
        return poster_id

    async def place_section(
        self,
        poster_id: str,
        section_name: str,
        text: str,
        figure_uris: list[str] | None = None,
    ) -> None:
        section_index = self._section_counts[poster_id]
        self._section_counts[poster_id] += 1
        self._sections[poster_id].append(
            {
                "index": section_index,
                "section_name": section_name,
                "text": text,
                "figure_uris": figure_uris or [],
            }
        )

    async def render_poster(self, poster_id: str) -> str:
        metadata = self._posters[poster_id]
        result = await client_registry.call_tool(
            "image_tools",
            "generate_image",
            {
                "prompt": _poster_hero_prompt(metadata, self._sections[poster_id]),
                "model": settings.mcp_image_tools_model,
                "resolution": settings.mcp_image_tools_resolution,
                "aspectRatio": "3:2" if metadata["orientation"] == "landscape" else "2:3",
                "mode": "image",
                "outputDir": settings.mcp_image_tools_output_dir,
            },
        )
        hero_path = _extract_image_path(result)
        poster_path = render_template_poster(
            project_id=metadata["project_id"],
            title=metadata["title"],
            hero_image_path=hero_path,
            sections=self._sections[poster_id],
            spotlight=metadata.get("spotlight"),
            takeaway=metadata.get("takeaway"),
            size=metadata["size"],
            orientation=metadata["orientation"],
        )
        return poster_path

    async def export_editable(self, poster_id: str) -> str:
        if not settings.keep_intermediate_outputs:
            return ""
        metadata = self._posters[poster_id]
        output_path = str(
            unique_artifact_path("posters", project_id=metadata["project_id"], suffix="_poster_brief.md")
        )
        Path(output_path).write_text(_poster_brief(metadata, self._sections[poster_id]))
        return output_path

    async def set_copy(
        self,
        poster_id: str,
        title: str,
        spotlight: str,
        takeaway: str,
    ) -> None:
        self._posters[poster_id]["title"] = title
        self._posters[poster_id]["spotlight"] = spotlight
        self._posters[poster_id]["takeaway"] = takeaway


class VideoTools:
    def __init__(self, backend: str) -> None:
        self.backend = backend
        self._scripts: dict[str, str] = {}

    async def create_script(
        self,
        project_id: str,
        title: str,
        duration_minutes: int,
        narration_style: str,
        teleprompter_script: str,
        scenes: list[dict],
    ) -> str:
        script_uri = str(unique_artifact_path("videos", project_id=project_id, suffix="_video_script.md"))
        script_content = _format_video_script(
            title=title,
            duration_minutes=duration_minutes,
            narration_style=narration_style,
            teleprompter_script=teleprompter_script,
            scenes=scenes,
        )
        Path(script_uri).write_text(script_content)
        self._scripts[script_uri] = script_content
        return script_uri

    async def submit_avatar_video_job(
        self,
        project_id: str,
        script_uri: str,
        avatar_id: str,
        voice_id: str,
    ) -> str:
        script = await self._read_script(script_uri)
        if self.backend != "avatar":
            raise RuntimeError("Avatar video requested, but VideoTools is not using avatar backend.")
        result = await client_registry.call_tool(
            "avatar_video_tools",
            "render_avatar",
            {
                "avatarPath": avatar_id,
                "audioPath": voice_id,
                "transcript": script,
            },
        )
        return _extract_uri(result)

    async def prepare_avatar_audio(self, project_id: str, audio_path: str) -> str:
        suffix = Path(audio_path).suffix.lower()
        if suffix == ".wav":
            return audio_path
        output_path = str(unique_artifact_path("audio", project_id=project_id, suffix="_avatar_audio.wav"))
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-y",
            "-i",
            audio_path,
            "-ar",
            "16000",
            "-ac",
            "1",
            output_path,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed to convert avatar audio: {stderr.decode().strip()}")
        return output_path

    async def create_animation_video(
        self,
        project_id: str,
        title: str,
        script_uri: str,
        scenes: list[dict],
        manim_code: str,
        scene_name: str,
    ) -> str:
        del title, scenes
        if self.backend != "animation":
            raise RuntimeError("Animation video requested, but VideoTools is not using animation backend.")
        await self._read_script(script_uri)
        return await _render_manim_code(
            project_id=project_id,
            python_code=manim_code,
            scene_name=scene_name,
        )

    async def _read_script(self, script_uri: str) -> str:
        if script_uri in self._scripts:
            return self._scripts[script_uri]
        path = Path(script_uri)
        if path.exists():
            return path.read_text()
        if script_uri.startswith("mcp://"):
            resource = await client_registry.call_tool(
                "resources",
                "read_resource",
                {"uri": script_uri},
            )
            if isinstance(resource, dict):
                for key in ("content", "text", "script", "teleprompter_script"):
                    if isinstance(resource.get(key), str):
                        return resource[key]
        raise ValueError(f"Could not read video script from {script_uri}")

async def load_presentation_tools() -> PresentationTools:
    return PresentationTools()


async def load_poster_tools() -> PosterTools:
    await client_registry.get_tools("image_tools")
    return PosterTools()


async def load_video_tools(avatar_required: bool = False) -> VideoTools:
    if avatar_required:
        if not settings.mcp_avatar_video_tools_url:
            raise RuntimeError(
                "Missing avatar video tools URL. Set MCP_AVATAR_VIDEO_TOOLS_URL "
                "to the avatar renderer MCP base URL."
            )
        await client_registry.get_tools("avatar_video_tools")
        return VideoTools("avatar")
    if not settings.mcp_animation_video_tools_url:
        raise RuntimeError(
            "Missing animation video renderer URL. Set MCP_ANIMATION_VIDEO_TOOLS_URL "
            "to the wstcpyt/manim-mcp base URL."
        )
    return VideoTools("animation")


def _extract_uri(result: Any, fallback: str | None = None) -> str:
    if isinstance(result, str):
        if result.lower().startswith("error:"):
            raise RuntimeError(result)
        return result
    if isinstance(result, dict) and isinstance(result.get("error"), str):
        raise RuntimeError(result["error"])
    if isinstance(result, dict) and isinstance(result.get("uri"), str):
        return result["uri"]
    if isinstance(result, dict) and isinstance(result.get("url"), str):
        return result["url"]
    if isinstance(result, dict) and isinstance(result.get("video_url"), str):
        return result["video_url"]
    if isinstance(result, dict) and isinstance(result.get("video_uri"), str):
        return result["video_uri"]
    if isinstance(result, dict) and isinstance(result.get("job_id"), str):
        return result["job_id"]
    if isinstance(result, dict) and isinstance(result.get("render_id"), str):
        return result["render_id"]
    if isinstance(result, dict) and isinstance(result.get("progress_url"), str):
        return result["progress_url"]
    if isinstance(result, dict) and isinstance(result.get("file_path"), str):
        return result["file_path"]
    if isinstance(result, dict) and isinstance(result.get("path"), str):
        return result["path"]
    if fallback:
        return fallback
    raise TypeError(f"MCP tool response must be a URI string or dict with 'uri'. Got {result!r}.")


def _extract_id(result: Any, keys: str | tuple[str, ...]) -> str:
    key_options = (keys,) if isinstance(keys, str) else keys
    if isinstance(result, dict):
        for key in key_options:
            if key in result:
                return str(result[key])
    if isinstance(result, str):
        return result
    raise TypeError(f"MCP tool response must include one of {key_options!r}. Got {result!r}.")


def _target_slug(target: str) -> str:
    normalized = target.lower().replace(" ", "_")
    extension = {
        "powerpoint": "pptx",
        "pptx": "pptx",
        "google_slides": "gslides",
        "google-slides": "gslides",
        "slides": "gslides",
    }.get(normalized, normalized)
    return f"presentation.{extension}"


async def _render_manim_code(
    project_id: str,
    python_code: str,
    scene_name: str,
) -> str:
    base_url = (settings.mcp_animation_video_tools_url or "").rstrip("/")
    if not base_url:
        raise RuntimeError("MCP_ANIMATION_VIDEO_TOOLS_URL must be set for the Manim renderer.")

    workspace_dir = settings.mcp_animation_video_workspace_dir.rstrip("/") or "/manim/temp"
    render_id = uuid4().hex
    container_path = f"{workspace_dir}/{project_id}_{render_id}.py"
    await _http_json(
        "POST",
        f"{base_url}/write-file?{urlencode({'filepath': container_path, 'overwrite': 'true'})}",
        {"content": python_code},
    )
    render_query = urlencode(
        {
            "filepath": container_path,
            "scene_name": scene_name,
            "quality": settings.animation_video_quality,
            "format": "mp4",
        }
    )
    render_result = await _http_json(
        "POST",
        f"{base_url}/run-manim?{render_query}",
    )
    if not isinstance(render_result, dict):
        raise TypeError(f"Manim renderer returned an unsupported response: {render_result!r}")
    if render_result.get("status") != "success":
        raise RuntimeError(f"Manim render failed: {render_result.get('error') or render_result!r}")

    files = render_result.get("files") or []
    video_file = next(
        (
            item
            for item in files
            if isinstance(item, dict)
            and str(item.get("name") or item.get("path") or "").lower().endswith(".mp4")
        ),
        None,
    )
    if not video_file:
        raise RuntimeError(f"Manim renderer returned no MP4 file: {render_result!r}")

    download_url = video_file.get("download_url")
    if not isinstance(download_url, str):
        path = video_file.get("path")
        if not isinstance(path, str):
            raise RuntimeError(f"Manim MP4 file has no download URL/path: {video_file!r}")
        download_url = f"/download-file?{urlencode({'filepath': path})}"

    output_path = unique_artifact_path("videos", project_id=project_id, suffix="_animation.mp4")
    await _http_download(urljoin(f"{base_url}/", download_url.lstrip("/")), output_path)
    return str(output_path)


async def _http_json(method: str, url: str, payload: dict[str, Any] | None = None) -> Any:
    return await asyncio.to_thread(_http_json_sync, method, url, payload)


def _http_json_sync(method: str, url: str, payload: dict[str, Any] | None = None) -> Any:
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = Request(url, data=data, headers=headers, method=method)
    with urlopen(request, timeout=600) as response:
        return json.loads(response.read().decode("utf-8"))


async def _http_download(url: str, output_path: Path) -> None:
    await asyncio.to_thread(_http_download_sync, url, output_path)


def _http_download_sync(url: str, output_path: Path) -> None:
    request = Request(url, method="GET")
    with urlopen(request, timeout=600) as response:
        output_path.write_bytes(response.read())


def _format_video_script(
    title: str,
    duration_minutes: int,
    narration_style: str,
    teleprompter_script: str,
    scenes: list[dict],
) -> str:
    scene_lines = "\n\n".join(
        [
            (
                f"## Scene {index}: {scene.get('scene_title', 'Untitled')}\n"
                f"Estimated seconds: {scene.get('estimated_seconds', '')}\n"
                f"Narration: {scene.get('narration', '')}\n"
                f"Visual cues: {', '.join(scene.get('visual_cues', []))}"
            )
            for index, scene in enumerate(scenes, start=1)
        ]
    )
    return (
        f"# {title}\n\n"
        f"Duration: {duration_minutes} minutes\n"
        f"Narration style: {narration_style}\n\n"
        "## Teleprompter Script\n\n"
        f"{teleprompter_script}\n\n"
        "## Scene Plan\n\n"
        f"{scene_lines}\n"
    )


def _poster_hero_prompt(metadata: dict[str, Any], sections: list[dict[str, Any]]) -> str:
    brief = _poster_brief(metadata, sections, max_section_chars=220, max_sections=5)
    return (
        "Create one cinematic hero illustration for a research poster. "
        "Do not include any text, letters, labels, captions, equations, logos, or "
        "watermarks inside the image. Focus on a single dramatic visual with strong "
        "scientific symbolism, clear composition, and high contrast lighting.\n\n"
        f"{brief}"
    )[:3900]


def _poster_brief(
    metadata: dict[str, Any],
    sections: list[dict[str, Any]],
    max_section_chars: int = 420,
    max_sections: int | None = None,
) -> str:
    chosen_sections = sections[:max_sections] if max_sections else sections
    section_lines = "\n\n".join(
        (
            f"## {section['section_name']}\n"
            f"{_compact_text(str(section['text']), max_section_chars)}"
        )
        for section in chosen_sections
    )
    return (
        f"# Poster Brief\n\n"
        f"Title: {metadata['title']}\n"
        f"Size: {metadata['size']}\n"
        f"Orientation: {metadata['orientation']}\n\n"
        f"Template: {metadata.get('template_uri') or 'default'}\n\n"
        f"{section_lines}\n"
    )


def _compact_text(text: str, max_chars: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 1].rstrip() + "..."


def _extract_image_path(result: Any) -> str:
    if isinstance(result, list):
        for item in result:
            try:
                return _extract_image_path(item)
            except TypeError:
                continue
        raise TypeError(f"image_tools response did not include an image path or URI: {result!r}")
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        if result.get("type") == "file" and isinstance(result.get("url"), str):
            return result["url"]
        if result.get("type") == "text" and isinstance(result.get("text"), str):
            try:
                return _extract_image_path(json.loads(result["text"]))
            except (json.JSONDecodeError, TypeError):
                pass
        resource = result.get("resource")
        if isinstance(resource, dict) and isinstance(resource.get("uri"), str):
            return resource["uri"]
        saved_files = result.get("savedFiles")
        if isinstance(saved_files, list) and saved_files and isinstance(saved_files[0], str):
            return saved_files[0]
        for key in (
            "uri",
            "url",
            "path",
            "filePath",
            "imagePath",
            "outputPath",
        ):
            value = result.get(key)
            if isinstance(value, str):
                return value
    raise TypeError(f"image_tools response did not include a saved image path: {result!r}")


def _extract_animation_uri(result: Any) -> str | None:
    if isinstance(result, str) and _looks_like_video_path(result):
        return result
    if isinstance(result, dict):
        for key in ("uri", "video_uri", "file_path", "path", "output_path", "output_file"):
            value = result.get(key)
            if isinstance(value, str) and _looks_like_video_path(value):
                return value
        files = result.get("files")
        if isinstance(files, list):
            for item in files:
                if not isinstance(item, dict):
                    continue
                for key in ("uri", "path", "file_path", "output_path", "name"):
                    value = item.get(key)
                    if isinstance(value, str) and _looks_like_video_path(value):
                        return value
    return None


def _extract_animation_download_path(result: Any) -> str | None:
    if isinstance(result, dict):
        for key in ("download_path", "download_filepath", "filepath", "path"):
            value = result.get(key)
            if isinstance(value, str) and value:
                return value
        files = result.get("files")
        if isinstance(files, list):
            for item in files:
                if not isinstance(item, dict):
                    continue
                for key in ("path", "file_path", "name"):
                    value = item.get(key)
                    if isinstance(value, str) and _looks_like_video_path(value):
                        return value
    return None


def _publish_animation_artifact(project_id: str, uri: str) -> str:
    path = Path(uri)
    if not path.exists():
        raise RuntimeError(
            "Animation MCP server returned a non-local artifact reference. "
            f"Expected a local video path, got: {uri}"
        )
    output_path = unique_artifact_path("videos", project_id=project_id, suffix=path.suffix or "_animation.mp4")
    output_path.write_bytes(path.read_bytes())
    return str(output_path)


def _write_downloaded_artifact(output_path: Path, result: Any) -> None:
    if isinstance(result, (bytes, bytearray)):
        output_path.write_bytes(bytes(result))
        return
    if isinstance(result, str):
        path = Path(result)
        if path.exists():
            output_path.write_bytes(path.read_bytes())
            return
    if isinstance(result, dict):
        for key in ("uri", "path", "file_path"):
            value = result.get(key)
            if isinstance(value, str) and Path(value).exists():
                output_path.write_bytes(Path(value).read_bytes())
                return
        for key in ("content", "text", "data"):
            value = result.get(key)
            if isinstance(value, str):
                output_path.write_text(value, encoding="utf-8")
                return
    raise RuntimeError(f"Could not materialize downloaded animation artifact from result: {result!r}")


def _looks_like_video_path(value: str) -> bool:
    lowered = value.lower()
    return lowered.endswith(".mp4") or lowered.endswith(".mov") or lowered.endswith(".webm")

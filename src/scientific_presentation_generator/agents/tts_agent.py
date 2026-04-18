from __future__ import annotations

import asyncio
from pathlib import Path

from scientific_presentation_generator.config.settings import settings
from scientific_presentation_generator.utils.paths import unique_artifact_path


async def generate_tts_audio(project_id: str, text: str) -> str:
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY must be set for TTS generation.")
    if not text.strip():
        raise RuntimeError("TTS generation requires non-empty narration text.")

    output_path = unique_artifact_path("audio", project_id=project_id, suffix="_narration.mp3")
    await asyncio.to_thread(_generate_tts_audio_sync, text, output_path)
    return str(output_path)


async def generate_tts_audio_segments(project_id: str, segments: list[str]) -> list[str]:
    tasks = []
    output_paths: list[Path] = []
    for index, segment in enumerate(segments, start=1):
        if not segment.strip():
            continue
        output_path = unique_artifact_path("audio", project_id=project_id, suffix=f"_narration_scene_{index:02d}.mp3")
        output_paths.append(output_path)
        tasks.append(asyncio.to_thread(_generate_tts_segment_with_tail_sync, segment, output_path))
    if not tasks:
        raise RuntimeError("TTS generation requires at least one non-empty narration segment.")
    await asyncio.gather(*tasks)
    return [str(path) for path in output_paths]


def _generate_tts_audio_sync(text: str, output_path: Path) -> None:
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("openai is required for TTS generation.") from exc

    client = OpenAI(api_key=settings.openai_api_key)
    with client.audio.speech.with_streaming_response.create(
        model=settings.tts_model_name,
        voice=settings.tts_voice,
        input=text,
    ) as response:
        response.stream_to_file(output_path)


def _generate_tts_segment_with_tail_sync(text: str, output_path: Path) -> None:
    _generate_tts_audio_sync(text, output_path)
    _append_trailing_silence_sync(output_path, tail_seconds=0.45)


def _append_trailing_silence_sync(audio_path: Path, tail_seconds: float) -> None:
    padded_path = audio_path.with_name(f"{audio_path.stem}_padded{audio_path.suffix}")
    command = [
        "ffmpeg",
        "-y",
        "-i",
        str(audio_path),
        "-f",
        "lavfi",
        "-t",
        f"{tail_seconds:.2f}",
        "-i",
        "anullsrc=channel_layout=mono:sample_rate=24000",
        "-filter_complex",
        "[0:a][1:a]concat=n=2:v=0:a=1[a]",
        "-map",
        "[a]",
        "-c:a",
        "libmp3lame",
        "-q:a",
        "2",
        str(padded_path),
    ]
    import subprocess

    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed to pad TTS segment: {result.stderr.strip()}")
    padded_path.replace(audio_path)

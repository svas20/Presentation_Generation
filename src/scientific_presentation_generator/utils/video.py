from __future__ import annotations

import asyncio
from pathlib import Path

from scientific_presentation_generator.utils.paths import unique_artifact_path


async def merge_audio_video(project_id: str, video_path: str, audio_path: str) -> str:
    output_path = unique_artifact_path("videos", project_id=project_id, suffix="_final_video.mp4")
    video_duration = await media_duration(video_path)
    audio_duration = await media_duration(audio_path)

    if video_duration <= 0:
        raise RuntimeError(f"Video duration is invalid for {video_path}")
    if audio_duration <= 0:
        raise RuntimeError(f"Audio duration is invalid for {audio_path}")

    if audio_duration > video_duration:
        pad_duration = max(audio_duration - video_duration, 0.0)
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-y",
            "-i",
            video_path,
            "-i",
            audio_path,
            "-filter_complex",
            f"[0:v]tpad=stop_mode=clone:stop_duration={pad_duration:.3f}[v]",
            "-map",
            "[v]",
            "-map",
            "1:a",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(output_path),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    else:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-y",
            "-i",
            video_path,
            "-i",
            audio_path,
            "-af",
            f"apad=whole_dur={video_duration:.3f}",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-shortest",
            str(output_path),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )

    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed to merge audio and video: {stderr.decode().strip()}")
    if not await has_audio_stream(str(output_path)):
        raise RuntimeError("ffmpeg created a final video without an audio stream.")
    return str(output_path)


async def concatenate_audio_segments(project_id: str, audio_paths: list[str]) -> str:
    if not audio_paths:
        raise RuntimeError("Cannot concatenate an empty audio segment list.")
    if len(audio_paths) == 1:
        return audio_paths[0]

    concat_file = unique_artifact_path("audio", project_id=project_id, suffix="_concat.txt")
    output_path = unique_artifact_path("audio", project_id=project_id, suffix="_narration.mp3")
    concat_file.write_text(
        "\n".join(f"file '{Path(path).resolve().as_posix()}'" for path in audio_paths),
        encoding="utf-8",
    )

    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
        "-c:a",
        "libmp3lame",
        "-q:a",
        "2",
        str(output_path),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed to concatenate audio segments: {stderr.decode().strip()}")
    return str(output_path)


async def media_duration(path: str) -> float:
    proc = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    if proc.returncode != 0:
        return 0.0
    try:
        return float(stdout.decode().strip())
    except ValueError:
        return 0.0


async def has_audio_stream(path: str) -> bool:
    proc = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a",
        "-show_entries",
        "stream=codec_type",
        "-of",
        "csv=p=0",
        path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    return proc.returncode == 0 and bool(stdout.decode().strip())

from __future__ import annotations

from pathlib import Path

from scientific_presentation_generator.agents.image_generation_agent import generate_image_asset
from scientific_presentation_generator.agents.tts_agent import generate_tts_audio, generate_tts_audio_segments
from scientific_presentation_generator.config.settings import settings
from scientific_presentation_generator.graph.state import ArtifactRef, ConferenceGraphState
from scientific_presentation_generator.llm import generate_structured_response
from scientific_presentation_generator.mcp_layer.prompt_context import build_video_user_prompt
from scientific_presentation_generator.mcp_layer.resources import read_research_summary
from scientific_presentation_generator.mcp_layer.tools import VideoTools, load_video_tools
from scientific_presentation_generator.prompts.video import (
    VIDEO_CODE_PROMPT,
    VIDEO_CODE_REVIEW_PROMPT,
    VIDEO_PROMPT,
)
from scientific_presentation_generator.schemas.video import VideoCodePlan, VideoPlan
from scientific_presentation_generator.utils.paths import unique_artifact_path
from scientific_presentation_generator.utils.progress import log
from scientific_presentation_generator.utils.video import concatenate_audio_segments, media_duration, merge_audio_video


async def video_node(state: ConferenceGraphState) -> dict:
    research_summary_uri = state.get("research_summary_uri")
    if not research_summary_uri:
        return {"errors": ["Video Agent skipped: missing research_summary_uri"]}

    try:
        avatar_required = bool(state["conference_requirements"].get("avatar_required", False))
        backend = "Avatar Renderer MCP" if avatar_required else "wstcpyt Manim MCP"
        log(f"Video Agent: loading {backend} tools.")
        tools = await load_video_tools(avatar_required=avatar_required)
        log("Video Agent: reading research summary.")
        summary = await read_research_summary(research_summary_uri)
        artifacts = await _create_video_artifacts(tools, summary, research_summary_uri, state)
        return {"video_artifacts": artifacts}
    except Exception as exc:
        return {"errors": [f"Video Agent failed: {exc}"]}


async def _create_video_artifacts(
    tools: VideoTools,
    summary: dict,
    research_summary_uri: str,
    state: ConferenceGraphState,
) -> list[ArtifactRef]:
    requirements = state["conference_requirements"]
    user_prompt = await build_video_user_prompt(
        state["project_id"],
        requirements,
        research_summary_uri,
        summary,
    )
    log("Video Agent: generating video plan with OpenAI.")
    plan = await generate_structured_response(
        VideoPlan,
        VIDEO_PROMPT,
        user_prompt,
    )
    log(f"Video Agent: creating script with {len(plan.scenes)} scene(s).")
    script_uri = await tools.create_script(
        project_id=state["project_id"],
        title=plan.title,
        duration_minutes=requirements["video_duration_minutes"],
        narration_style=requirements["narration_style"],
        teleprompter_script=plan.teleprompter_script,
        scenes=[scene.model_dump() for scene in plan.scenes],
    )

    artifacts: list[ArtifactRef] = [{"kind": "talk_script", "uri": script_uri, "status": "created"}]
    narration_text = _narration_text(plan)
    if requirements.get("avatar_required", False):
        avatar_path = await _resolve_avatar_path(state, summary)
        log("Video Agent: generating avatar narration audio with OpenAI TTS.")
        mp3_audio_path = await generate_tts_audio(state["project_id"], narration_text)
        audio_path = await tools.prepare_avatar_audio(
            state["project_id"],
            mp3_audio_path,
        )
        video_uri = await tools.submit_avatar_video_job(
            project_id=state["project_id"],
            script_uri=script_uri,
            avatar_id=avatar_path,
            voice_id=audio_path,
        )
        artifacts.append({"kind": "avatar_video", "uri": video_uri, "status": "created"})
    else:
        scenes = [scene.model_dump() for scene in plan.scenes]
        log("Video Agent: generating per-scene narration audio with OpenAI TTS.")
        scene_audio_paths = await generate_tts_audio_segments(
            state["project_id"],
            _scene_narration_segments(plan),
        )
        timed_scenes = await _apply_audio_driven_scene_timing(scenes, scene_audio_paths)
        audio_uri = await concatenate_audio_segments(state["project_id"], scene_audio_paths)
        log("Video Agent: generating Manim code directly with OpenAI.")
        code_plan = await generate_structured_response(
            VideoCodePlan,
            VIDEO_CODE_PROMPT,
            _video_code_prompt(plan, timed_scenes, research_summary_uri, state, summary),
        )
        if _needs_layout_repair(code_plan.python_code):
            log("Video Agent: repairing Manim code for layout safety.")
            code_plan = await generate_structured_response(
                VideoCodePlan,
                VIDEO_CODE_REVIEW_PROMPT,
                _video_code_review_prompt(code_plan, plan, timed_scenes, summary),
            )
        manim_code = _sanitize_python_string_literals(code_plan.python_code)
        manim_code = _sanitize_nonpositive_run_times(manim_code)
        manim_code = _sanitize_fragile_animation_calls(manim_code)
        manim_code = _with_manim_layout_helpers(manim_code)
        if settings.keep_intermediate_outputs:
            manim_code_uri = str(unique_artifact_path("videos", project_id=state["project_id"], suffix="_manim_code.py"))
            Path(manim_code_uri).write_text(manim_code)
        log(f"Video Agent: rendering Manim scene {code_plan.scene_name}.")
        try:
            silent_video_uri = await tools.create_animation_video(
                project_id=state["project_id"],
                title=plan.title,
                script_uri=script_uri,
                scenes=timed_scenes,
                manim_code=manim_code,
                scene_name=code_plan.scene_name,
            )
        except Exception as exc:
            log("Video Agent: render failed, rewriting Manim code for runtime safety.")
            code_plan = await generate_structured_response(
                VideoCodePlan,
                VIDEO_CODE_REVIEW_PROMPT,
                _video_render_repair_prompt(code_plan, plan, timed_scenes, summary, str(exc)),
            )
            manim_code = _sanitize_python_string_literals(code_plan.python_code)
            manim_code = _sanitize_nonpositive_run_times(manim_code)
            manim_code = _sanitize_fragile_animation_calls(manim_code)
            manim_code = _with_manim_layout_helpers(manim_code)
            if settings.keep_intermediate_outputs:
                repaired_uri = str(
                    unique_artifact_path("videos", project_id=state["project_id"], suffix="_manim_code_repaired.py")
                )
                Path(repaired_uri).write_text(manim_code)
            silent_video_uri = await tools.create_animation_video(
                project_id=state["project_id"],
                title=plan.title,
                script_uri=script_uri,
                scenes=timed_scenes,
                manim_code=manim_code,
                scene_name=code_plan.scene_name,
            )
        log("Video Agent: merging animation and narration with ffmpeg.")
        final_video_uri = await merge_audio_video(state["project_id"], silent_video_uri, audio_uri)
        artifacts.append({"kind": "animation_video", "uri": final_video_uri, "status": "created"})
    return artifacts


async def _resolve_avatar_path(state: ConferenceGraphState, summary: dict) -> str:
    requirements = state["conference_requirements"]
    existing = requirements.get("avatar_path") or _find_input_avatar(state)
    if existing:
        return existing

    log("Video Agent: generating avatar portrait image.")
    return await generate_image_asset(
        project_id=state["project_id"],
        title="Scientific presenter avatar",
        visual_type="image",
        description=(
            "A realistic, professional scientific presenter portrait suitable for "
            "a talking-head research video."
        ),
        generation_prompt=(
            "Create a front-facing professional scientific presenter portrait. "
            "Use neutral conference lighting, clear face, simple background, and "
            "a trustworthy academic style. The image should work as input for a "
            "talking-head avatar renderer."
        ),
        source_uri=state.get("research_summary_uri"),
        source_context=str(summary),
        aspect_ratio="1:1",
    )


def _find_input_avatar(state: ConferenceGraphState) -> str | None:
    for resource in state.get("input_resources", []):
        uri = str(resource.get("source_path") or resource.get("uri") or "")
        name = str(resource.get("name") or uri).lower()
        kind = str(resource.get("kind") or "").lower()
        if kind not in {"figure", "image", "resource"}:
            continue
        if Path(uri).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            continue
        if any(token in name for token in ("avatar", "headshot", "portrait", "presenter", "speaker")):
            return uri
    return None


def _scene_narration_script(scenes: list[dict]) -> str:
    return "\n\n".join(
        str(scene.get("narration", "")).strip()
        for scene in scenes
        if str(scene.get("narration", "")).strip()
    )


def _narration_text(plan: VideoPlan) -> str:
    teleprompter = str(plan.teleprompter_script).strip()
    if teleprompter:
        return teleprompter
    return _scene_narration_script([scene.model_dump() for scene in plan.scenes])


def _scene_narration_segments(plan: VideoPlan) -> list[str]:
    segments = []
    for scene in plan.scenes:
        narration = str(scene.narration).strip()
        fallback = str(scene.scene_title).strip()
        segments.append(narration or fallback)
    if any(segment.strip() for segment in segments):
        return segments
    teleprompter = str(plan.teleprompter_script).strip()
    if not teleprompter:
        return []
    return [paragraph.strip() for paragraph in teleprompter.split("\n\n") if paragraph.strip()]


async def _apply_audio_driven_scene_timing(original_scenes: list[dict], audio_paths: list[str]) -> list[dict]:
    timed_scenes: list[dict] = []
    for index, scene in enumerate(original_scenes):
        updated = dict(scene)
        audio_duration = await media_duration(audio_paths[index]) if index < len(audio_paths) else 0.0
        updated["estimated_seconds"] = _scene_hold_seconds(audio_duration, scene.get("estimated_seconds"))
        timed_scenes.append(updated)
    return timed_scenes


def _scene_hold_seconds(audio_duration: float, fallback_seconds: object) -> float:
    if audio_duration > 0:
        return round(max(audio_duration + 0.35, 1.0), 2)
    try:
        fallback = float(fallback_seconds)
    except (TypeError, ValueError):
        fallback = 8.0
    return round(max(fallback, 1.0), 2)


def _video_code_prompt(
    plan: VideoPlan,
    timed_scenes: list[dict],
    research_summary_uri: str,
    state: ConferenceGraphState,
    summary: dict,
) -> str:
    return (
        "Generate a complete Manim video from the following scientific paper context.\n\n"
        f"Project ID: {state['project_id']}\n"
        f"Research summary URI: {research_summary_uri}\n"
        f"Paper title: {summary.get('title', '')}\n"
        f"Motivation: {summary.get('motivation', '')}\n"
        f"Methods: {summary.get('methods', [])}\n"
        f"Key results: {summary.get('key_results', [])}\n"
        f"Conclusion: {summary.get('conclusion', '')}\n\n"
        f"Video title: {plan.title}\n"
        f"Teleprompter script: {plan.teleprompter_script}\n"
        f"Timed scene plan: {timed_scenes}\n\n"
        "Create visually varied scenes that match the science, pacing, and narration. "
        "Use different compositions for architecture, comparisons, attention flow, benchmarks, "
        "and takeaway scenes instead of reusing one repeated layout. Use the runtime layout helpers "
        "`fit_text_to_box`, `boxed_text`, `labeled_panel`, `caption_under`, `keep_in_frame`, "
        "`fit_group_to_frame`, `safe_arrange`, `resolve_text_overlaps`, `assert_no_text_overlaps`, "
        "and `finalize_layout` whenever they reduce the risk of text overflow or object overlap. "
        "Every composed scene group must call `finalize_layout(..., resolve_overlap=True, check_overlap=True)` "
        "before it is animated on screen."
    )


def _with_manim_layout_helpers(python_code: str) -> str:
    return f"{_MANIM_LAYOUT_HELPERS}\n\n{python_code}"


def _needs_layout_repair(python_code: str) -> bool:
    text_constructors = sum(
        python_code.count(token)
        for token in ("Text(", "MarkupText(", "Paragraph(", "Tex(", "MathTex(")
    )
    has_layout_finalize = "finalize_layout(" in python_code
    has_overlap_checks = "assert_no_text_overlaps(" in python_code or "resolve_text_overlaps(" in python_code
    custom_helper_defs = any(
        marker in python_code
        for marker in (
            "def fit_text_to_box",
            "def boxed_text",
            "def labeled_panel",
            "def finalize_layout",
        )
    )
    return text_constructors >= 3 and (not has_layout_finalize or not has_overlap_checks or custom_helper_defs)


def _video_code_review_prompt(
    code_plan: VideoCodePlan,
    plan: VideoPlan,
    timed_scenes: list[dict],
    summary: dict,
) -> str:
    return (
        "Review this Manim code for layout safety and rewrite it to avoid overlapping or cropped text.\n\n"
        f"Paper title: {summary.get('title', '')}\n"
        f"Key results: {summary.get('key_results', [])}\n"
        f"Timed scenes: {timed_scenes}\n"
        f"Video title: {plan.title}\n"
        f"Scene name: {code_plan.scene_name}\n\n"
        f"Current code:\n{code_plan.python_code}\n\n"
        "Keep the same scientific scope, but simplify crowded diagrams and enforce finalize_layout checks."
    )


def _video_render_repair_prompt(
    code_plan: VideoCodePlan,
    plan: VideoPlan,
    timed_scenes: list[dict],
    summary: dict,
    render_error: str,
) -> str:
    return (
        "The following Manim code failed at render time. Rewrite it so it preserves the same scientific story "
        "but removes the runtime hazard.\n\n"
        f"Paper title: {summary.get('title', '')}\n"
        f"Key results: {summary.get('key_results', [])}\n"
        f"Timed scenes: {timed_scenes}\n"
        f"Video title: {plan.title}\n"
        f"Scene name: {code_plan.scene_name}\n"
        f"Render error: {render_error}\n\n"
        f"Current code:\n{code_plan.python_code}\n\n"
        "Requirements:\n"
        "- Preserve the same scene order, topic coverage, and timing targets.\n"
        "- Remove any brittle numeric indexing into VGroups, submobjects, or helper return values.\n"
        "- Bind reusable objects to named variables and reuse those variables directly.\n"
        "- Avoid assumptions about child counts or child ordering inside helper-built groups.\n"
        "- Keep layouts simple and robust enough to render without manual fixes.\n"
        "- Use the runtime layout helpers directly and do not redefine them locally.\n"
        "- Return complete valid Python code only.\n"
    )


def _sanitize_python_string_literals(source: str) -> str:
    result: list[str] = []
    index = 0
    in_string = False
    quote = ""
    triple = False
    escaped = False

    while index < len(source):
        char = source[index]
        ahead = source[index : index + 3]

        if not in_string:
            if ahead in {'"""', "'''"}:
                in_string = True
                triple = True
                quote = ahead
                result.append(ahead)
                index += 3
                continue
            if char in {'"', "'"}:
                in_string = True
                triple = False
                quote = char
                result.append(char)
                index += 1
                continue
            result.append(char)
            index += 1
            continue

        if triple:
            if ahead == quote:
                in_string = False
                triple = False
                result.append(ahead)
                index += 3
                continue
            result.append(char)
            index += 1
            continue

        if escaped:
            result.append(char)
            escaped = False
            index += 1
            continue
        if char == "\\":
            result.append(char)
            escaped = True
            index += 1
            continue
        if char == quote:
            in_string = False
            result.append(char)
            index += 1
            continue
        if char == "\n":
            result.append("\\n")
            index += 1
            continue
        result.append(char)
        index += 1

    return "".join(result)


def _sanitize_nonpositive_run_times(source: str) -> str:
    import re

    def replace(match: re.Match[str]) -> str:
        value = match.group("value")
        try:
            numeric = float(value)
        except ValueError:
            return match.group(0)
        if numeric > 0:
            return match.group(0)
        return f"{match.group('prefix')}0.01"

    pattern = re.compile(r"(?P<prefix>\brun_time\s*=\s*)(?P<value>-?(?:\d+(?:\.\d*)?|\.\d+))")
    return pattern.sub(replace, source)


def _sanitize_fragile_animation_calls(source: str) -> str:
    import re

    return re.sub(r"(?<![A-Za-z_])GrowArrow\(", "Create(", source)


_MANIM_LAYOUT_HELPERS = """
from manim import *
import numpy as np


def fit_text_to_box(text_mobject, box_mobject, padding=0.18, min_scale=0.32, buff=None):
    if buff is not None:
        padding = buff
    target_width = max(box_mobject.width - 2 * padding, 0.2)
    target_height = max(box_mobject.height - 2 * padding, 0.2)
    width_ratio = target_width / max(text_mobject.width, 1e-6)
    height_ratio = target_height / max(text_mobject.height, 1e-6)
    scale_factor = min(width_ratio, height_ratio, 1.0)
    scale_factor = max(scale_factor, min_scale)
    text_mobject.scale(scale_factor)
    text_mobject.move_to(box_mobject.get_center())
    return text_mobject


def boxed_text(
    text,
    width=3.0,
    height=0.9,
    font_size=28,
    box_cls=RoundedRectangle,
    padding=0.18,
    text_color=WHITE,
    fill_color="#1C1F2B",
    fill_opacity=0.92,
    stroke_color=WHITE,
    stroke_width=2,
    corner_radius=0.16,
    color=None,
    fill=None,
    stroke=None,
    **kwargs,
):
    if fill is not None:
        fill_color = fill
    if stroke is not None:
        stroke_color = stroke
    if color is not None:
        stroke_color = color
    if box_cls is RoundedRectangle:
        box = box_cls(width=width, height=height, corner_radius=corner_radius)
    else:
        box = box_cls(width=width, height=height)
    box.set_fill(fill_color, opacity=fill_opacity)
    box.set_stroke(stroke_color, width=stroke_width)
    label = Text(str(text), font_size=font_size, color=text_color, **kwargs)
    fit_text_to_box(label, box, padding=padding)
    return VGroup(box, label)


def labeled_panel(
    text,
    width=3.0,
    height=0.9,
    font_size=28,
    padding=0.18,
    text_color=WHITE,
    fill_color="#1C1F2B",
    fill_opacity=0.92,
    stroke_color=WHITE,
    stroke_width=2,
    corner_radius=0.16,
    color=None,
    fill=None,
    stroke=None,
    **kwargs,
):
    return boxed_text(
        text=text,
        width=width,
        height=height,
        font_size=font_size,
        box_cls=RoundedRectangle,
        padding=padding,
        text_color=text_color,
        fill_color=fill_color,
        fill_opacity=fill_opacity,
        stroke_color=stroke if stroke is not None else (color if color is not None else stroke_color),
        stroke_width=stroke_width,
        corner_radius=corner_radius,
        fill=fill,
        **kwargs,
    )


def caption_under(target, text, width=None, font_size=24, buff=0.14, color=WHITE, **kwargs):
    max_width = width if width is not None else max(target.width, 1.2)
    caption = Text(str(text), font_size=font_size, color=color, **kwargs)
    if caption.width > max_width:
        caption.scale(max_width / max(caption.width, 1e-6))
    caption.next_to(target, DOWN, buff=buff)
    return caption


def keep_in_frame(mobject, margin=0.35):
    max_x = config.frame_width / 2 - margin
    max_y = config.frame_height / 2 - margin
    shift_x = 0
    shift_y = 0
    if mobject.get_right()[0] > max_x:
        shift_x = max_x - mobject.get_right()[0]
    elif mobject.get_left()[0] < -max_x:
        shift_x = -max_x - mobject.get_left()[0]
    if mobject.get_top()[1] > max_y:
        shift_y = max_y - mobject.get_top()[1]
    elif mobject.get_bottom()[1] < -max_y:
        shift_y = -max_y - mobject.get_bottom()[1]
    if shift_x or shift_y:
        mobject.shift(np.array([shift_x, shift_y, 0]))
    return mobject


def fit_group_to_frame(group, width_margin=0.45, height_margin=0.45):
    max_width = max(config.frame_width - 2 * width_margin, 0.2)
    max_height = max(config.frame_height - 2 * height_margin, 0.2)
    width_ratio = max_width / max(group.width, 1e-6)
    height_ratio = max_height / max(group.height, 1e-6)
    scale_factor = min(width_ratio, height_ratio, 1.0)
    group.scale(scale_factor)
    return keep_in_frame(group, margin=min(width_margin, height_margin))


def safe_arrange(group, direction=DOWN, buff=0.25, frame_margin=0.35, **kwargs):
    group.arrange(direction, buff=buff, **kwargs)
    return fit_group_to_frame(group, width_margin=frame_margin, height_margin=frame_margin)


def _overlaps(a, b, padding=0.06):
    left = max(a.get_left()[0], b.get_left()[0]) - padding
    right = min(a.get_right()[0], b.get_right()[0]) + padding
    bottom = max(a.get_bottom()[1], b.get_bottom()[1]) - padding
    top = min(a.get_top()[1], b.get_top()[1]) + padding
    return left < right and bottom < top


def _text_nodes(root):
    nodes = []
    if isinstance(root, (Text, MarkupText, Paragraph, Tex, MathTex)):
        nodes.append(root)
    if hasattr(root, "submobjects"):
        for child in root.submobjects:
            nodes.extend(_text_nodes(child))
    return nodes


def _non_text_nodes(root):
    nodes = []
    if isinstance(root, (Text, MarkupText, Paragraph, Tex, MathTex)):
        return nodes
    if hasattr(root, "get_left") and hasattr(root, "get_right") and hasattr(root, "get_top") and hasattr(root, "get_bottom"):
        nodes.append(root)
    if hasattr(root, "submobjects"):
        for child in root.submobjects:
            nodes.extend(_non_text_nodes(child))
    return nodes


def reserve_title_space(group, title_gap=0.18):
    texts = _text_nodes(group)
    if not texts:
        return group
    headline = None
    for text in texts:
        if text.get_center()[1] < config.frame_height * 0.18:
            continue
        if headline is None or text.width > headline.width:
            headline = text
    if headline is None:
        return group
    headline_bottom = headline.get_bottom()[1] - title_gap
    for node in _non_text_nodes(group):
        if node is headline:
            continue
        if node.get_top()[1] > headline_bottom:
            node.shift(np.array([0.0, headline_bottom - node.get_top()[1], 0.0]))
    return group


def resolve_text_overlaps(group, padding=0.08, max_passes=8):
    texts = _text_nodes(group)
    if len(texts) < 2:
        return group
    for _ in range(max_passes):
        moved = False
        for index, first in enumerate(texts):
            for second in texts[index + 1:]:
                if first is second:
                    continue
                if not _overlaps(first, second, padding=padding):
                    continue
                delta = second.get_center() - first.get_center()
                if np.linalg.norm(delta[:2]) < 1e-6:
                    delta = np.array([0.0, -1.0, 0.0])
                direction = delta / max(np.linalg.norm(delta), 1e-6)
                first.shift(np.array([-direction[0], 1.0, 0.0]) * 0.05)
                second.shift(np.array([direction[0], -1.0, 0.0]) * 0.05)
                moved = True
        fit_group_to_frame(group, width_margin=0.45, height_margin=0.45)
        if not moved:
            break
    return group


def assert_no_text_overlaps(group, padding=0.06):
    texts = _text_nodes(group)
    for index, first in enumerate(texts):
        for second in texts[index + 1:]:
            if first is second:
                continue
            if _overlaps(first, second, padding=padding):
                return False
    return True


def finalize_layout(*mobjects, width_margin=0.45, height_margin=0.45, resolve_overlap=True, check_overlap=True):
    if len(mobjects) == 1:
        group = mobjects[0]
    else:
        group = VGroup(*mobjects)
    try:
        reserve_title_space(group)
        fit_group_to_frame(group, width_margin=width_margin, height_margin=height_margin)
        if resolve_overlap:
            resolve_text_overlaps(group)
            reserve_title_space(group)
            fit_group_to_frame(group, width_margin=width_margin, height_margin=height_margin)
        if check_overlap and not assert_no_text_overlaps(group):
            resolve_text_overlaps(group, padding=0.04, max_passes=12)
            reserve_title_space(group)
            fit_group_to_frame(group, width_margin=width_margin, height_margin=height_margin)
    except Exception:
        return group
    return group
""".strip()

from __future__ import annotations

import json
import re
from typing import Any, get_args, get_origin
from typing import TypeVar

from pydantic import BaseModel

from scientific_presentation_generator.config.settings import settings
from scientific_presentation_generator.utils.progress import log

SchemaT = TypeVar("SchemaT", bound=BaseModel)


def get_chat_model():
    try:
        from langchain_openai import ChatOpenAI
    except ImportError as exc:
        raise RuntimeError(
            "langchain-openai is required for LLM-backed generation. "
            "Install the project dependencies from pyproject.toml."
        ) from exc

    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY must be set for LLM-backed generation.")

    return ChatOpenAI(model=settings.model_name, api_key=settings.openai_api_key)


async def generate_structured_response(
    schema: type[SchemaT],
    system_prompt: str,
    user_prompt: str,
) -> SchemaT:
    model = get_chat_model().bind(response_format={"type": "json_object"})
    json_system_prompt = (
        f"{system_prompt.strip()}\n\n"
        "Return a valid JSON object only. "
        "The response must be strict JSON with no markdown or extra text."
    )
    messages: list[tuple[str, str]] = [
        ("system", json_system_prompt),
        ("user", user_prompt),
    ]
    last_error: Exception | None = None
    last_preview = ""

    for attempt in range(3):
        response = await model.ainvoke(messages)
        try:
            return _validate_structured_response(schema, response, user_prompt)
        except Exception as exc:
            last_error = exc
            raw_text = _coerce_response_text(response) or repr(response)
            last_preview = raw_text[:500].replace("\n", " ")
            log(
                f"Structured response parse failed for {schema.__name__} "
                f"(attempt {attempt + 1}/3): {exc}. Preview: {last_preview}"
            )
            messages = [
                ("system", json_system_prompt),
                ("user", user_prompt),
                (
                    "system",
                    _repair_instruction(schema, raw_text, str(exc)),
                ),
            ]

    if last_error is not None:
        raise RuntimeError(
            f"Failed to parse {schema.__name__} after 3 attempts. "
            f"Last error: {last_error}. Response preview: {last_preview}"
        ) from last_error
    raise RuntimeError(f"Failed to generate {schema.__name__}.")


def _validate_structured_response(
    schema: type[SchemaT],
    response: object,
    user_prompt: str,
) -> SchemaT:
    if isinstance(response, schema):
        return response
    content = _coerce_response_text(response)
    if content is not None:
        return _validate_structured_text(schema, content, user_prompt)
    if isinstance(response, str):
        return _validate_structured_text(schema, response, user_prompt)
    normalized = _normalize_for_schema(schema, response, user_prompt)
    return schema.model_validate(normalized)


def _validate_structured_text(
    schema: type[SchemaT],
    text: str,
    user_prompt: str,
) -> SchemaT:
    cleaned = text.strip()
    try:
        return schema.model_validate_json(cleaned)
    except Exception:
        pass

    extracted = _extract_first_json_object(cleaned)
    if extracted is not None:
        try:
            return schema.model_validate_json(extracted)
        except Exception:
            pass

    decoded = _decode_first_json_value(cleaned)
    if decoded is not None:
        normalized = _normalize_for_schema(schema, decoded, user_prompt)
        return schema.model_validate(normalized)

    data = json.loads(cleaned)
    normalized = _normalize_for_schema(schema, data, user_prompt)
    return schema.model_validate(normalized)


def _extract_first_json_object(text: str) -> str | None:
    start = text.find("{")
    if start == -1:
        return None

    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def _coerce_response_text(response: object) -> str | None:
    if isinstance(response, str):
        return response

    if isinstance(response, dict):
        content = response.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                    continue
                if isinstance(item, dict):
                    text = item.get("text")
                    if isinstance(text, str):
                        parts.append(text)
            if parts:
                return "\n".join(parts)
        try:
            return json.dumps(response)
        except Exception:
            return str(response)

    content = getattr(response, "content", None)
    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
                continue
            if isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        if parts:
            return "\n".join(parts)

    model_dump = getattr(response, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump()
        if isinstance(dumped, dict):
            return _coerce_response_text(dumped)
        if isinstance(dumped, str):
            return dumped

    text = getattr(response, "text", None)
    if isinstance(text, str):
        return text

    return None


def _decode_first_json_value(text: str) -> object | None:
    decoder = json.JSONDecoder()
    for start in range(len(text)):
        if text[start] not in "[{":
            continue
        try:
            value, _ = decoder.raw_decode(text[start:])
            return value
        except json.JSONDecodeError:
            continue
    return None


def _repair_instruction(schema: type[SchemaT], raw_text: str, error_text: str) -> str:
    schema_json = json.dumps(schema.model_json_schema(), separators=(",", ":"))
    return (
        "Your previous response was invalid. Return exactly one valid JSON object "
        "and nothing else. No markdown, no code fences, no commentary, no trailing text. "
        f"It must satisfy this JSON schema: {schema_json}. "
        f"Validation error: {error_text}. "
        f"Previous invalid response: {raw_text}"
    )


def _normalize_for_schema(schema: type[SchemaT], value: object, user_prompt: str) -> object:
    if not isinstance(value, dict):
        return value

    normalized = _apply_schema_aliases(schema.__name__, dict(value), user_prompt)
    inferred_project_id = _infer_project_id(user_prompt)

    for name, field in schema.model_fields.items():
        annotation = field.annotation
        origin = get_origin(annotation)
        args = get_args(annotation)

        if name not in normalized or normalized[name] is None:
            if name == "project_id" and inferred_project_id:
                normalized[name] = inferred_project_id
            elif origin is list:
                normalized[name] = []
            elif annotation is str and not field.is_required():
                normalized[name] = ""
            continue

        current = normalized[name]
        if origin is list:
            item_type = args[0] if args else None
            items = _coerce_list_field(current, item_type)
            if _is_pydantic_model_type(item_type):
                items = [
                    _normalize_for_schema(item_type, item, user_prompt)
                    for item in items
                ]
            normalized[name] = items
            continue

        if annotation is str and not isinstance(current, str):
            normalized[name] = str(current)

    return normalized


def _coerce_list_field(value: object, item_type: object | None) -> list[object]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, str):
        if _is_pydantic_model_type(item_type):
            return []
        items = [
            part.strip(" -\t")
            for part in re.split(r"(?:\r?\n|;|•)", value)
            if part.strip()
        ]
        if items:
            return items
        stripped = value.strip()
        return [stripped] if stripped else []
    if isinstance(value, dict):
        return [value]
    return [value]


def _infer_project_id(user_prompt: str) -> str | None:
    match = re.search(r'"project_id"\s*:\s*"([^"]+)"', user_prompt)
    if match:
        return match.group(1)
    return None


def _is_pydantic_model_type(value: object) -> bool:
    return isinstance(value, type) and issubclass(value, BaseModel)


def _apply_schema_aliases(schema_name: str, data: dict[str, Any], user_prompt: str) -> dict[str, Any]:
    normalized = dict(data)

    if schema_name == "PosterPlan" and isinstance(normalized.get("poster_plan"), dict):
        wrapped = dict(normalized["poster_plan"])
        wrapped.setdefault("sections", normalized.get("sections", []))
        normalized = wrapped
    if schema_name == "PosterPlan" and "title" not in normalized:
        for key in ("poster_title", "name"):
            if isinstance(normalized.get(key), str):
                normalized["title"] = normalized[key]
                break

    if schema_name == "PresentationStrategy":
        if "audience_focus" not in normalized and isinstance(normalized.get("audience"), str):
            normalized["audience_focus"] = normalized["audience"]
        elif isinstance(normalized.get("audience_focus"), dict):
            focus = normalized["audience_focus"]
            if isinstance(focus.get("primary_audience"), str):
                normalized["audience_focus"] = focus["primary_audience"]
            else:
                normalized["audience_focus"] = json.dumps(focus)
        if isinstance(normalized.get("section_flow"), list):
            normalized["section_flow"] = [
                _coerce_section_flow_item(item)
                for item in normalized["section_flow"]
            ]

    if schema_name == "PresentationStoryboard":
        if "title" not in normalized and isinstance(normalized.get("presentation_title"), str):
            normalized["title"] = normalized["presentation_title"]
        if "PresentationStoryboard" in normalized and isinstance(normalized["PresentationStoryboard"], list):
            normalized = {
                "title": normalized.get("title") or normalized.get("presentation_title") or "Presentation",
                "slides": normalized["PresentationStoryboard"],
            }

    if schema_name == "PosterSection" or schema_name == "PosterCopySection":
        if "section_name" not in normalized and isinstance(normalized.get("heading"), str):
            normalized["section_name"] = normalized["heading"]
        if "section_name" not in normalized and isinstance(normalized.get("name"), str):
            normalized["section_name"] = normalized["name"]
        if "text" not in normalized:
            body = normalized.get("body")
            if body is None:
                body = normalized.get("content")
            if body is None:
                body = normalized.get("goal")
            if isinstance(body, list):
                normalized["text"] = "\n".join(str(item) for item in body if str(item).strip())
            elif body is not None:
                normalized["text"] = str(body)

    if schema_name == "VideoScene":
        if "scene_title" not in normalized:
            for key in ("title", "scene_name", "name"):
                if isinstance(normalized.get(key), str):
                    normalized["scene_title"] = normalized[key]
                    break
        if "estimated_seconds" not in normalized:
            for key in ("seconds", "duration", "duration_seconds", "estimated_duration"):
                value = normalized.get(key)
                if isinstance(value, (int, float)):
                    normalized["estimated_seconds"] = int(round(value))
                    break
        if "estimated_seconds" not in normalized:
            normalized["estimated_seconds"] = _default_scene_seconds(user_prompt)

    if schema_name == "VideoCodePlan":
        if "python_code" not in normalized:
            for key in ("code", "manim_code", "source", "script"):
                if isinstance(normalized.get(key), str):
                    normalized["python_code"] = normalized[key]
                    break

    if schema_name == "StoryboardSlide":
        alias_type = normalized.get("slide_type")
        if isinstance(alias_type, str):
            normalized["slide_type"] = _normalize_slide_type(alias_type)
        if "purpose" not in normalized:
            for key in ("speaker_intent", "main_idea", "summary"):
                if isinstance(normalized.get(key), str):
                    normalized["purpose"] = normalized[key]
                    break
        if "key_takeaway" not in normalized:
            for key in ("main_idea", "summary", "purpose"):
                if isinstance(normalized.get(key), str):
                    normalized["key_takeaway"] = normalized[key]
                    break

    return normalized


def _normalize_slide_type(value: str) -> str:
    canonical = value.strip().lower()
    mapping = {
        "hook": "title",
        "intro": "title",
        "concept": "problem",
        "taxonomy": "section",
        "methods": "approach",
        "method": "approach",
        "overview": "section",
        "closing": "conclusion",
        "summary": "conclusion",
    }
    return mapping.get(canonical, canonical if canonical in {
        "title",
        "problem",
        "approach",
        "architecture",
        "results",
        "comparison",
        "impact",
        "conclusion",
        "section",
        "custom",
    } else "custom")


def _default_scene_seconds(user_prompt: str) -> int:
    match = re.search(r'"video_duration_minutes"\s*:\s*(\d+)', user_prompt)
    if not match:
        return 12
    total_seconds = max(60, int(match.group(1)) * 60)
    scene_count = len(re.findall(r'"scene_number"\s*:', user_prompt))
    if scene_count <= 0:
        return 12
    return max(6, round(total_seconds / scene_count))


def _coerce_section_flow_item(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("section_title", "title", "name", "heading"):
            item = value.get(key)
            if isinstance(item, str):
                return item
        return json.dumps(value)
    return str(value)

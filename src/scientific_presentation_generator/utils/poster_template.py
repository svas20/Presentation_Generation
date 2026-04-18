from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from scientific_presentation_generator.utils.paths import unique_artifact_path


WIDTH = 1600
HEIGHT = 2400
PADDING = 88
TITLE_COLOR = "#f5f1dd"
TEXT_COLOR = "#eef2f5"
MUTED_COLOR = "#c9d1d9"
ACCENT_COLOR = "#ffbf47"
CARD_COLOR = (13, 20, 31, 224)
CARD_BODY_MIN_SIZE = 22
CARD_BODY_MAX_SIZE = 28


def render_template_poster(
    project_id: str,
    title: str,
    hero_image_path: str,
    sections: list[dict[str, Any]],
    spotlight: str | None,
    takeaway: str | None,
    size: str,
    orientation: str,
) -> str:
    del size, orientation
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), "#08131f")
    hero = _load_hero(hero_image_path)
    canvas.alpha_composite(hero, (0, 0))

    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    title_font = _fit_font(title.upper(), 74, 58, WIDTH - (2 * PADDING), bold=True)
    section_title_font = _font(34, bold=True)
    body_font = _font(27)
    takeaway_font = _font(34, bold=True)

    title_lines = _wrap(title.upper(), 22)
    y = 72
    for line in title_lines[:2]:
        draw.text((PADDING, y), line, fill=TITLE_COLOR, font=title_font)
        y += int(_line_height(title_font) * 1.15)

    hero_panel_top = 235
    hero_panel_height = 1060
    gradient = Image.new("RGBA", (WIDTH, hero_panel_height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gradient)
    for i in range(hero_panel_height):
        alpha = int(180 * (i / hero_panel_height))
        gd.line((0, i, WIDTH, i), fill=(6, 12, 20, alpha))
    overlay.alpha_composite(gradient, (0, hero_panel_top))

    spotlight_text = _short(spotlight or _find_spotlight(sections), 180)
    spotlight_box = (PADDING, 1100, WIDTH - PADDING, 1295)
    _rounded_box(draw, spotlight_box, radius=22, fill=(9, 18, 29, 200), outline=(255, 191, 71, 180))
    _draw_fitted_paragraph(
        draw=draw,
        text=spotlight_text,
        box=(spotlight_box[0] + 28, spotlight_box[1] + 24, spotlight_box[2] - 28, spotlight_box[3] - 24),
        fill=TEXT_COLOR,
        preferred_size=29,
        min_size=24,
    )

    cards_top = 1365
    gap = 28
    card_width = int((WIDTH - (2 * PADDING) - (2 * gap)) / 3)
    selected_sections = _poster_sections(sections)
    for index, section in enumerate(selected_sections):
        left = PADDING + index * (card_width + gap)
        box = (left, cards_top, left + card_width, 1910)
        _rounded_box(draw, box, radius=22, fill=CARD_COLOR, outline=(91, 141, 166, 120))
        header = _section_title(section["section_name"])
        draw.text((left + 28, cards_top + 26), header, fill=TITLE_COLOR, font=section_title_font)
        _draw_fitted_paragraph(
            draw=draw,
            text=_poster_body_copy(section["text"]),
            box=(left + 28, cards_top + 92, left + card_width - 28, 1878),
            fill=TEXT_COLOR,
            preferred_size=CARD_BODY_MAX_SIZE,
            min_size=CARD_BODY_MIN_SIZE,
        )

    takeaway_text = _short(takeaway or (selected_sections[-1]["text"] if selected_sections else title), 170)
    takeaway_box = (PADDING, 2015, WIDTH - PADDING, 2260)
    _rounded_box(draw, takeaway_box, radius=24, fill=(11, 18, 28, 235), outline=(255, 191, 71, 200))
    draw.text((takeaway_box[0] + 32, takeaway_box[1] + 28), "KEY TAKEAWAY", fill=ACCENT_COLOR, font=takeaway_font)
    _draw_fitted_paragraph(
        draw=draw,
        text=takeaway_text,
        box=(takeaway_box[0] + 32, takeaway_box[1] + 86, takeaway_box[2] - 32, takeaway_box[3] - 24),
        fill=MUTED_COLOR,
        preferred_size=29,
        min_size=24,
    )

    final_image = Image.alpha_composite(canvas, overlay).convert("RGB")
    output_path = unique_artifact_path("posters", project_id=project_id, suffix="_poster.png")
    final_image.save(output_path, format="PNG")
    return str(output_path)


def _load_hero(path: str) -> Image.Image:
    hero = Image.open(path).convert("RGBA")
    hero = ImageOps.fit(hero, (WIDTH, 1240), method=Image.Resampling.LANCZOS)
    hero = ImageEnhance.Color(hero).enhance(1.08)
    hero = ImageEnhance.Contrast(hero).enhance(1.05)
    return hero.filter(ImageFilter.GaussianBlur(radius=0.2))


def _poster_sections(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    chosen = [section for section in sections if section.get("text")]
    if not chosen:
        return [
            {"section_name": "Big Idea", "text": "Attention-only sequence modeling changes how information flows across a sequence."},
            {"section_name": "Approach", "text": "The model uses self-attention and feed-forward layers to replace recurrent chains."},
            {"section_name": "Impact", "text": "The design improved translation quality while enabling far more parallel computation."},
        ]
    if len(chosen) >= 3:
        return chosen[:3]
    while len(chosen) < 3:
        chosen.append(chosen[-1])
    return chosen


def _find_spotlight(sections: list[dict[str, Any]]) -> str:
    for section in sections:
        if section.get("text"):
            return section["text"]
    return "Research highlights at a glance."


def _section_title(text: str) -> str:
    cleaned = " ".join(text.split())
    if not cleaned:
        return "SECTION"
    words = cleaned.split()
    return " ".join(words[:3]).upper()


def _short(text: str, limit: int) -> str:
    cleaned = " ".join(str(text).split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "..."


def _wrap(text: str, width: int) -> list[str]:
    return textwrap.wrap(text, width=width, break_long_words=False)


def _poster_body_copy(text: str) -> str:
    cleaned = " ".join(str(text).split())
    cleaned = cleaned.replace("; ", ". ")
    sentences = [part.strip() for part in cleaned.split(".") if part.strip()]
    return ". ".join(sentences[:3]) + ("." if sentences else "")


def _rounded_box(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], radius: int, fill, outline) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=2)


def _font(size: int, bold: bool = False):
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            from PIL import ImageFont

            return ImageFont.truetype(candidate, size=size)
    from PIL import ImageFont

    return ImageFont.load_default()


def _fit_font(text: str, preferred_size: int, min_size: int, max_width: int, bold: bool = False):
    for size in range(preferred_size, min_size - 1, -2):
        font = _font(size, bold=bold)
        if _text_width(font, text) <= max_width:
            return font
    return _font(min_size, bold=bold)


def _draw_fitted_paragraph(
    draw: ImageDraw.ImageDraw,
    text: str,
    box: tuple[int, int, int, int],
    fill,
    preferred_size: int,
    min_size: int,
) -> None:
    max_width = box[2] - box[0]
    max_height = box[3] - box[1]
    for size in range(preferred_size, min_size - 1, -1):
        font = _font(size)
        lines = _wrap_to_pixels(text, font, max_width)
        line_height = _line_height(font)
        total_height = line_height * len(lines)
        if total_height <= max_height:
            y = box[1]
            for line in lines:
                draw.text((box[0], y), line, fill=fill, font=font)
                y += line_height
            return

    font = _font(min_size)
    lines = _wrap_to_pixels(_short(text, 180), font, max_width)
    y = box[1]
    line_height = _line_height(font)
    for line in lines[: max(1, max_height // max(line_height, 1))]:
        draw.text((box[0], y), line, fill=fill, font=font)
        y += line_height


def _wrap_to_pixels(text: str, font, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if _text_width(font, candidate) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _text_width(font, text: str) -> int:
    left, _, right, _ = font.getbbox(text or " ")
    return right - left


def _line_height(font) -> int:
    _, top, _, bottom = font.getbbox("Ag")
    return int((bottom - top) * 1.28)

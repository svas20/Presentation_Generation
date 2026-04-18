from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from mcp.server.fastmcp import FastMCP
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, MSO_CONNECTOR
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt


DECKS: dict[str, Presentation] = {}

BG_COLOR = RGBColor(255, 255, 255)
PANEL_COLOR = RGBColor(245, 245, 245)
SURFACE_ALT = RGBColor(236, 236, 236)
ACCENT_A = RGBColor(15, 15, 15)
ACCENT_B = RGBColor(82, 82, 82)
ACCENT_C = RGBColor(180, 180, 180)
TEXT_PRIMARY = RGBColor(10, 10, 10)
TEXT_MUTED = RGBColor(90, 90, 90)


def create_deck(
    project_id: str,
    target: str,
    title: str,
    template_uri: str | None = None,
    slide_format: str = "16:9",
) -> dict[str, str]:
    if target not in {"powerpoint", "pptx"}:
        raise ValueError(f"Unsupported deck target for this service: {target}")

    presentation = Presentation(template_uri) if template_uri else Presentation()
    if slide_format == "16:9":
        presentation.slide_width = Inches(13.333)
        presentation.slide_height = Inches(7.5)

    deck_id = f"{project_id}_{uuid4().hex}"
    DECKS[deck_id] = presentation

    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    _style_slide_background(slide, presentation)
    _add_title_slide(slide, title)
    return {"deck_id": deck_id}


def add_slide(
    deck_id: str,
    title: str,
    body: list[str] | str,
    speaker_notes: str = "",
    figure_uris: list[str] | None = None,
) -> dict[str, int]:
    del speaker_notes
    presentation = _deck(deck_id)
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    _style_slide_background(slide, presentation)
    _add_slide_title(slide, title)

    bullets = body if isinstance(body, list) else [line.strip() for line in body.splitlines() if line.strip()]

    text_panel = slide.shapes.add_shape(
        MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
        Inches(0.65),
        Inches(1.18),
        Inches(4.0),
        Inches(5.62),
    )
    text_panel.fill.solid()
    text_panel.fill.fore_color.rgb = PANEL_COLOR
    text_panel.line.color.rgb = ACCENT_C
    text_panel.line.width = Pt(1.0)

    visual_panel = slide.shapes.add_shape(
        MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
        Inches(4.9),
        Inches(1.18),
        Inches(7.78),
        Inches(5.62),
    )
    visual_panel.fill.solid()
    visual_panel.fill.fore_color.rgb = SURFACE_ALT
    visual_panel.line.color.rgb = ACCENT_A
    visual_panel.line.width = Pt(1.2)

    visual_label = slide.shapes.add_textbox(Inches(5.16), Inches(1.34), Inches(3.9), Inches(0.28))
    vp = visual_label.text_frame.paragraphs[0]
    vp.text = "Figure / Chart"
    for run in vp.runs:
        run.font.size = Pt(14)
        run.font.bold = True
        run.font.color.rgb = TEXT_MUTED

    _add_text_column(slide, bullets[:4])

    valid_figures = 0
    valid_paths: list[Path] = []
    for figure_uri in figure_uris or []:
        path = _local_path(figure_uri)
        if path and path.exists():
            valid_paths.append(path)
    if valid_paths:
        _add_figure_gallery(slide, valid_paths[:2])
        valid_figures = len(valid_paths[:2])

    if valid_figures == 0:
        _add_scientific_visual(slide, title, bullets)

    return {"slide_index": len(presentation.slides) - 1}


def save_deck(deck_id: str, target: str, output_path: str) -> dict[str, str]:
    if target not in {"powerpoint", "pptx"}:
        raise ValueError(f"Unsupported deck target for this service: {target}")
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _deck(deck_id).save(path)
    return {"uri": str(path)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the presentation tools MCP server.")
    parser.add_argument("--host", default=os.getenv("MCP_PRESENTATION_TOOLS_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MCP_PRESENTATION_TOOLS_PORT", "8000")))
    args = parser.parse_args()

    mcp = FastMCP(
        "scientific-presentation-tools",
        host=args.host,
        port=args.port,
        streamable_http_path="/mcp",
    )
    mcp.tool()(create_deck)
    mcp.tool()(add_slide)
    mcp.tool()(save_deck)
    mcp.run(transport="streamable-http")


def _deck(deck_id: str) -> Presentation:
    try:
        return DECKS[deck_id]
    except KeyError as exc:
        raise ValueError(f"Unknown deck_id: {deck_id}") from exc


def _local_path(uri: str) -> Path | None:
    if uri.startswith("file://"):
        return Path(uri.removeprefix("file://"))
    path = Path(uri)
    return path if path.is_absolute() else None


def _style_slide_background(slide, presentation: Presentation) -> None:
    background = slide.shapes.add_shape(
        MSO_AUTO_SHAPE_TYPE.RECTANGLE,
        Inches(0),
        Inches(0),
        presentation.slide_width,
        presentation.slide_height,
    )
    background.fill.solid()
    background.fill.fore_color.rgb = BG_COLOR
    background.line.fill.background()

    top_band = slide.shapes.add_shape(
        MSO_AUTO_SHAPE_TYPE.RECTANGLE,
        Inches(0),
        Inches(0),
        presentation.slide_width,
        Inches(0.22),
    )
    top_band.fill.solid()
    top_band.fill.fore_color.rgb = ACCENT_A
    top_band.line.fill.background()


def _add_title_slide(slide, title: str) -> None:
    banner = slide.shapes.add_shape(
        MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
        Inches(0.85),
        Inches(0.95),
        Inches(7.25),
        Inches(2.75),
    )
    banner.fill.solid()
    banner.fill.fore_color.rgb = RGBColor(248, 248, 248)
    banner.line.color.rgb = ACCENT_A
    banner.line.width = Pt(1.6)

    title_box = slide.shapes.add_textbox(Inches(1.05), Inches(1.2), Inches(6.8), Inches(1.5))
    title_frame = title_box.text_frame
    title_frame.word_wrap = True
    paragraph = title_frame.paragraphs[0]
    paragraph.text = title
    paragraph.alignment = PP_ALIGN.LEFT
    for run in paragraph.runs:
        run.font.size = Pt(26)
        run.font.bold = True
        run.font.color.rgb = TEXT_PRIMARY

    subtitle_box = slide.shapes.add_textbox(Inches(1.05), Inches(2.7), Inches(6.0), Inches(0.5))
    sub = subtitle_box.text_frame.paragraphs[0]
    sub.text = "Scientific presentation deck"
    for run in sub.runs:
        run.font.size = Pt(16)
        run.font.color.rgb = TEXT_MUTED

    _add_title_visual(slide)


def _add_slide_title(slide, title: str) -> None:
    title_box = slide.shapes.add_textbox(Inches(0.7), Inches(0.45), Inches(11.9), Inches(0.7))
    title_frame = title_box.text_frame
    title_frame.word_wrap = True
    paragraph = title_frame.paragraphs[0]
    paragraph.text = title
    paragraph.alignment = PP_ALIGN.LEFT
    for run in paragraph.runs:
        run.font.size = Pt(24)
        run.font.bold = True
        run.font.color.rgb = TEXT_PRIMARY


def _add_title_visual(slide) -> None:
    card = slide.shapes.add_shape(
        MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
        Inches(8.55),
        Inches(1.1),
        Inches(3.7),
        Inches(4.95),
    )
    card.fill.solid()
    card.fill.fore_color.rgb = RGBColor(248, 248, 248)
    card.line.color.rgb = ACCENT_A
    card.line.width = Pt(1.0)

    labels = [("Problem", RGBColor(235, 235, 235)), ("Method", RGBColor(215, 215, 215)), ("Result", RGBColor(195, 195, 195))]
    y = 2.0
    for text, color in labels:
        box = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
            Inches(9.05),
            Inches(y),
            Inches(2.2),
            Inches(0.62),
        )
        box.fill.solid()
        box.fill.fore_color.rgb = color
        box.line.fill.background()
        label = slide.shapes.add_textbox(Inches(9.15), Inches(y + 0.14), Inches(2.0), Inches(0.2))
        p = label.text_frame.paragraphs[0]
        p.text = text
        p.alignment = PP_ALIGN.CENTER
        for run in p.runs:
            run.font.size = Pt(12)
            run.font.bold = True
            run.font.color.rgb = TEXT_PRIMARY
        y += 1.02


def _add_scientific_visual(slide, title: str, bullets: list[str]) -> None:
    header = slide.shapes.add_textbox(Inches(5.18), Inches(1.55), Inches(4.5), Inches(0.4))
    p = header.text_frame.paragraphs[0]
    p.text = "Visual Summary"
    p.alignment = PP_ALIGN.LEFT
    for run in p.runs:
        run.font.size = Pt(20)
        run.font.bold = True
        run.font.color.rgb = TEXT_PRIMARY

    labels = [_shorten(item, 34) for item in bullets[:3]]
    while len(labels) < 3:
        labels.append(["Context", "Mechanism", "Takeaway"][len(labels)])

    positions = [(5.3, 2.18), (8.08, 3.25), (10.82, 2.18)]
    colors = [RGBColor(230, 230, 230), RGBColor(210, 210, 210), RGBColor(190, 190, 190)]
    centers: list[tuple[float, float]] = []
    for (x, y), color, label_text in zip(positions, colors, labels, strict=False):
        box = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
            Inches(x),
            Inches(y),
            Inches(2.9),
            Inches(1.15),
        )
        box.fill.solid()
        box.fill.fore_color.rgb = color
        box.line.fill.background()

        label = slide.shapes.add_textbox(Inches(x + 0.18), Inches(y + 0.22), Inches(2.54), Inches(0.7))
        tf = label.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = label_text
        p.alignment = PP_ALIGN.CENTER
        for run in p.runs:
            run.font.size = Pt(18)
            run.font.bold = True
            run.font.color.rgb = TEXT_PRIMARY
        centers.append((x + 1.45, y + 0.57))

    for start, end in ((0, 1), (1, 2), (0, 2)):
        line = slide.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT,
            Inches(centers[start][0]),
            Inches(centers[start][1]),
            Inches(centers[end][0]),
            Inches(centers[end][1]),
        )
        line.line.color.rgb = TEXT_MUTED
        line.line.width = Pt(1.2)

    footer = slide.shapes.add_textbox(Inches(5.18), Inches(5.96), Inches(6.7), Inches(0.35))
    p = footer.text_frame.paragraphs[0]
    p.text = _shorten(title, 42)
    p.alignment = PP_ALIGN.LEFT
    for run in p.runs:
        run.font.size = Pt(13)
        run.font.color.rgb = TEXT_MUTED


def _add_figure_gallery(slide, paths: list[Path]) -> None:
    if len(paths) == 1:
        _add_framed_picture(slide, paths[0], 5.18, 1.72, 7.2, 4.86)
        return

    _add_framed_picture(slide, paths[0], 5.18, 1.72, 3.45, 4.86)
    _add_framed_picture(slide, paths[1], 8.93, 1.72, 3.45, 4.86)


def _add_text_column(slide, bullets: list[str]) -> None:
    items = [_presentation_point_text(bullet) for bullet in bullets[:4] if bullet.strip()]
    if not items:
        return
    heading = slide.shapes.add_textbox(Inches(0.95), Inches(1.34), Inches(2.4), Inches(0.28))
    hp = heading.text_frame.paragraphs[0]
    hp.text = "Key Points"
    for run in hp.runs:
        run.font.size = Pt(14)
        run.font.bold = True
        run.font.color.rgb = TEXT_MUTED

    body_box = slide.shapes.add_textbox(Inches(1.0), Inches(1.74), Inches(3.25), Inches(4.72))
    tf = body_box.text_frame
    tf.word_wrap = True
    tf.margin_left = 0
    tf.margin_right = 0
    tf.margin_top = 0
    tf.margin_bottom = 0

    for index, bullet in enumerate(items):
        paragraph = tf.paragraphs[0] if index == 0 else tf.add_paragraph()
        paragraph.text = f"• {_shorten(bullet, 92)}"
        paragraph.alignment = PP_ALIGN.LEFT
        paragraph.space_after = Pt(12)
        for run in paragraph.runs:
            run.font.size = Pt(20)
            run.font.color.rgb = TEXT_PRIMARY


def _presentation_point_text(text: str) -> str:
    compact = " ".join(text.split())
    for separator in (":", ";", " - ", " -- "):
        if separator in compact:
            head, tail = compact.split(separator, 1)
            if len(head) >= 12:
                compact = head
                break
            compact = f"{head}: {tail.strip()}"
            break
    return compact


def _add_framed_picture(slide, path: Path, x: float, y: float, w: float, h: float) -> None:
    card = slide.shapes.add_shape(
        MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
        Inches(x),
        Inches(y),
        Inches(w),
        Inches(h),
    )
    card.fill.solid()
    card.fill.fore_color.rgb = RGBColor(252, 252, 252)
    card.line.color.rgb = ACCENT_C
    card.line.width = Pt(1.0)

    matte = slide.shapes.add_shape(
        MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
        Inches(x + 0.18),
        Inches(y + 0.18),
        Inches(w - 0.36),
        Inches(h - 0.36),
    )
    matte.fill.solid()
    matte.fill.fore_color.rgb = RGBColor(255, 255, 255)
    matte.line.fill.background()

    left = x + 0.32
    top = y + 0.32
    inner_w = w - 0.64
    inner_h = h - 0.64
    pic_w, pic_h = _fit_image(path, inner_w, inner_h)
    slide.shapes.add_picture(
        str(path),
        Inches(left + (inner_w - pic_w) / 2),
        Inches(top + (inner_h - pic_h) / 2),
        width=Inches(pic_w),
        height=Inches(pic_h),
    )


def _fit_image(path: Path, box_w: float, box_h: float) -> tuple[float, float]:
    try:
        with Image.open(path) as image:
            width, height = image.size
    except Exception:
        return box_w, box_h
    if width <= 0 or height <= 0:
        return box_w, box_h
    scale = min(box_w / width, box_h / height) * 0.96
    return width * scale, height * scale


def _shorten(text: str, max_len: int) -> str:
    compact = " ".join(text.split())
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1].rstrip(",;: ") + "..."


if __name__ == "__main__":
    main()

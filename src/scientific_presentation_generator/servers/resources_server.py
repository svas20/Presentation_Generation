from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP


DEFAULT_STORE_DIR = Path(os.getenv("RESOURCE_STORE_DIR", "/tmp/presentation_generation_resources"))
TEXT_SUFFIXES = {".csv", ".json", ".md", ".tex", ".txt", ".tsv"}
PDF_SUFFIXES = {".pdf"}
DOCX_SUFFIXES = {".docx"}
SPREADSHEET_SUFFIXES = {".xlsx"}
PRESENTATION_SUFFIXES = {".pptx"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}
MAX_INLINE_TEXT_CHARS = 50000


class ResourceStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.index_path = self.root / "index.json"
        self.root.mkdir(parents=True, exist_ok=True)

    def register_input_resource(
        self,
        project_id: str,
        path: str,
        name: str | None = None,
        kind: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        source_path = Path(path).expanduser()
        resource_name = _safe_name(name or source_path.name)
        uri = f"mcp://resources/{project_id}/inputs/{resource_name}"
        resource = {
            "uri": uri,
            "project_id": project_id,
            "name": resource_name,
            "kind": kind or _infer_kind(source_path),
            "description": description,
            "source_path": str(source_path),
        }
        self._upsert(uri, resource)
        return resource

    def write_resource(
        self,
        project_id: str,
        name: str,
        content: Any,
    ) -> dict[str, str]:
        resource_name = _safe_name(name)
        project_dir = self.root / project_id
        project_dir.mkdir(parents=True, exist_ok=True)
        content_path = project_dir / resource_name

        if isinstance(content, str):
            content_path.write_text(content)
            content_type = "text"
        else:
            content_path.write_text(json.dumps(content, indent=2))
            content_type = "json"

        uri = f"mcp://resources/{project_id}/{resource_name}"
        self._upsert(
            uri,
            {
                "uri": uri,
                "project_id": project_id,
                "name": resource_name,
                "kind": _infer_kind(content_path),
                "content_type": content_type,
                "content_path": str(content_path),
            },
        )
        return {"uri": uri}

    def read_resource(self, uri: str) -> Any:
        index = self._read_index()
        try:
            resource = index[uri]
        except KeyError as exc:
            raise ValueError(f"Unknown resource URI: {uri}") from exc

        content_path = resource.get("content_path")
        if isinstance(content_path, str):
            path = Path(content_path)
            if resource.get("content_type") == "json":
                return json.loads(path.read_text())
            return {"uri": uri, "content": path.read_text(), **resource}

        return self._with_optional_text_content(resource)

    def list_project_resources(self, project_id: str) -> list[dict[str, Any]]:
        return [
            resource
            for resource in self._read_index().values()
            if resource.get("project_id") == project_id
        ]

    def _with_optional_text_content(self, resource: dict[str, Any]) -> dict[str, Any]:
        source_path = resource.get("source_path")
        if not isinstance(source_path, str):
            return resource
        path = Path(source_path)
        if not path.exists():
            return resource

        suffix = path.suffix.lower()
        if suffix in TEXT_SUFFIXES:
            try:
                return {**resource, "content": path.read_text()[:MAX_INLINE_TEXT_CHARS]}
            except OSError:
                return resource

        if suffix in PDF_SUFFIXES:
            extracted = _extract_pdf_text(path)
            if extracted:
                return {**resource, "content": extracted[:MAX_INLINE_TEXT_CHARS]}

        if suffix in DOCX_SUFFIXES:
            extracted = _extract_docx_text(path)
            if extracted:
                return {**resource, "content": extracted[:MAX_INLINE_TEXT_CHARS]}

        if suffix in SPREADSHEET_SUFFIXES:
            extracted = _extract_xlsx_text(path)
            if extracted:
                return {**resource, "content": extracted[:MAX_INLINE_TEXT_CHARS]}

        if suffix in PRESENTATION_SUFFIXES:
            extracted = _extract_pptx_text(path)
            if extracted:
                return {**resource, "content": extracted[:MAX_INLINE_TEXT_CHARS]}

        if suffix in IMAGE_SUFFIXES:
            extracted = _extract_image_text(path)
            if extracted:
                return {**resource, "content": extracted[:MAX_INLINE_TEXT_CHARS]}

        try:
            return {**resource, "content": path.read_text()[:MAX_INLINE_TEXT_CHARS]}
        except OSError:
            return resource

    def _upsert(self, uri: str, resource: dict[str, Any]) -> None:
        index = self._read_index()
        index[uri] = resource
        self.index_path.write_text(json.dumps(index, indent=2))

    def _read_index(self) -> dict[str, dict[str, Any]]:
        if not self.index_path.exists():
            return {}
        return json.loads(self.index_path.read_text())


def register_input_resource(
    project_id: str,
    path: str,
    name: str | None = None,
    kind: str | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    return store.register_input_resource(project_id, path, name, kind, description)


def write_resource(project_id: str, name: str, content: Any) -> dict[str, str]:
    return store.write_resource(project_id, name, content)


def read_resource(uri: str) -> Any:
    return store.read_resource(uri)


def list_project_resources(project_id: str) -> list[dict[str, Any]]:
    return store.list_project_resources(project_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the resources MCP server.")
    parser.add_argument("--host", default=os.getenv("MCP_RESOURCES_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MCP_RESOURCES_PORT", "7999")))
    parser.add_argument("--store-dir", default=str(DEFAULT_STORE_DIR))
    args = parser.parse_args()

    global store
    store = ResourceStore(Path(args.store_dir))
    mcp = FastMCP(
        "scientific-presentation-resources",
        host=args.host,
        port=args.port,
        streamable_http_path="/mcp",
    )
    mcp.tool()(register_input_resource)
    mcp.tool()(write_resource)
    mcp.tool()(read_resource)
    mcp.tool()(list_project_resources)
    mcp.run(transport="streamable-http")


def _safe_name(name: str) -> str:
    return Path(name).name.replace(" ", "_")


def _infer_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".pdf", ".doc", ".docx", ".tex", ".md", ".txt"}:
        return "document"
    if suffix in {".csv", ".tsv", ".xlsx", ".json"}:
        return "dataset"
    if suffix in {".png", ".jpg", ".jpeg", ".svg", ".tif", ".tiff", ".webp"}:
        return "figure"
    if suffix in {".ppt", ".pptx", ".key"}:
        return "template"
    return "resource"


def _extract_pdf_text(path: Path) -> str | None:
    try:
        from pypdf import PdfReader
    except ImportError:
        return None

    try:
        reader = PdfReader(str(path))
    except Exception:
        return None

    parts: list[str] = []
    total_chars = 0
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        text = text.strip()
        if not text:
            continue
        parts.append(text)
        total_chars += len(text)
        if total_chars >= MAX_INLINE_TEXT_CHARS:
            break

    if not parts:
        return None
    return "\n\n".join(parts)


def _extract_docx_text(path: Path) -> str | None:
    try:
        from docx import Document
    except ImportError:
        return None

    try:
        document = Document(str(path))
    except Exception:
        return None

    parts = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    if not parts:
        return None
    return "\n".join(parts)


def _extract_xlsx_text(path: Path) -> str | None:
    try:
        from openpyxl import load_workbook
    except ImportError:
        return None

    try:
        workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    except Exception:
        return None

    parts: list[str] = []
    total_chars = 0
    for sheet in workbook.worksheets:
        parts.append(f"[Sheet] {sheet.title}")
        for row in sheet.iter_rows(values_only=True):
            values = [str(value).strip() for value in row if value not in (None, "")]
            if not values:
                continue
            line = " | ".join(values)
            parts.append(line)
            total_chars += len(line)
            if total_chars >= MAX_INLINE_TEXT_CHARS:
                break
        if total_chars >= MAX_INLINE_TEXT_CHARS:
            break
    if not parts:
        return None
    return "\n".join(parts)


def _extract_pptx_text(path: Path) -> str | None:
    try:
        from pptx import Presentation
    except ImportError:
        return None

    try:
        presentation = Presentation(str(path))
    except Exception:
        return None

    parts: list[str] = []
    for index, slide in enumerate(presentation.slides, start=1):
        slide_lines: list[str] = []
        for shape in slide.shapes:
            text = getattr(shape, "text", "")
            if isinstance(text, str) and text.strip():
                slide_lines.append(text.strip())
        if slide_lines:
            parts.append(f"[Slide {index}]")
            parts.extend(slide_lines)
        if sum(len(part) for part in parts) >= MAX_INLINE_TEXT_CHARS:
            break
    if not parts:
        return None
    return "\n".join(parts)


def _extract_image_text(path: Path) -> str | None:
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return None

    try:
        text = pytesseract.image_to_string(Image.open(path))
    except Exception:
        return None

    text = text.strip()
    return text or None


if __name__ == "__main__":
    main()


"""Portable workflow import/export helpers.

Supported formats: JSON, TXT, YAML, XML, PDF, DOCX and XLSX.
Every format transports the same canonical workflow definition.
"""

from __future__ import annotations

import io
import json
import re
import xml.etree.ElementTree as ET
from typing import Any

import yaml
from docx import Document
from openpyxl import Workbook, load_workbook
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

FORMAT_NAME = "tdf-agentic-workflow"
FORMAT_VERSION = 1
MAX_FILE_SIZE = 10 * 1024 * 1024

SUPPORTED_IMPORT_FORMATS = {
    ".json", ".txt", ".yaml", ".yml", ".xml",
    ".pdf", ".docx", ".xlsx",
}

EXPORT_MEDIA_TYPES = {
    "json": "application/json",
    "txt": "text/plain; charset=utf-8",
    "yaml": "application/yaml",
    "yml": "application/yaml",
    "xml": "application/xml",
    "pdf": "application/pdf",
    "docx": (
        "application/vnd.openxmlformats-officedocument."
        "wordprocessingml.document"
    ),
    "xlsx": (
        "application/vnd.openxmlformats-officedocument."
        "spreadsheetml.sheet"
    ),
}


def _remove_secrets(value: Any) -> Any:
    """Remove credential-like fields before sharing a workflow."""
    sensitive_terms = (
        "password",
        "passwd",
        "access_token",
        "refresh_token",
        "client_secret",
        "api_key",
        "authorization",
    )

    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            normalized_key = str(key).lower()
            if any(term in normalized_key for term in sensitive_terms):
                continue
            if normalized_key in {"secret", "token", "credential"}:
                continue
            cleaned[key] = _remove_secrets(item)
        return cleaned

    if isinstance(value, list):
        return [_remove_secrets(item) for item in value]

    return value


def make_export_payload(workflow: Any) -> dict[str, Any]:
    """Build the portable envelope from a database Workflow object."""
    return {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "source": {
            "workflow_id": workflow.id,
            "workflow_name": workflow.workflow_name,
            "description": workflow.description,
        },
        "workflow_definition": _remove_secrets(workflow.workflow_json),
    }


def _extract_json_or_yaml(text: str, extension: str) -> Any:
    """Parse structured text, including a JSON code block in TXT files."""
    text = text.strip()
    if not text:
        raise ValueError("The uploaded file is empty.")

    # First try the entire file as JSON.
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Support Markdown-style fenced JSON in TXT/DOCX/PDF.
    match = re.search(
        r"```(?:json)?\s*(.*?)```",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if match:
        try:
            return json.loads(match.group(1).strip())
        except json.JSONDecodeError:
            pass

    if extension in {".yaml", ".yml"}:
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError(f"Invalid YAML: {exc}") from exc

    if extension == ".txt":
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError:
            pass

    # Allows structured JSON embedded in a text document.
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass

    raise ValueError(
        "No valid workflow JSON was found in the uploaded file. "
        "The file must contain a supported workflow definition."
    )


def _read_document_text(data: bytes, extension: str) -> str:
    """Extract text from document formats that carry JSON as text."""
    if extension in {".txt", ".json", ".yaml", ".yml"}:
        return data.decode("utf-8-sig")

    if extension == ".pdf":
        reader = PdfReader(io.BytesIO(data))
        return "\n".join(page.extract_text() or "" for page in reader.pages)

    if extension == ".docx":
        document = Document(io.BytesIO(data))
        paragraphs = [paragraph.text for paragraph in document.paragraphs]

        for table in document.tables:
            for row in table.rows:
                paragraphs.append(
                    " | ".join(cell.text for cell in row.cells)
                )

        return "\n".join(paragraphs)

    if extension == ".xlsx":
        workbook = load_workbook(
            io.BytesIO(data),
            read_only=True,
            data_only=True,
        )
        try:
            rows = []
            for sheet in workbook.worksheets:
                for row in sheet.iter_rows(values_only=True):
                    rows.extend(
                        str(cell) for cell in row if cell is not None
                    )
            return "\n".join(rows)
        finally:
            workbook.close()

    raise ValueError(f"Unsupported document format: {extension}")


def _parse_xml(data: bytes) -> Any:
    """Read the XML format produced by this module."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid XML: {exc}") from exc

    if root.tag != "tdf-workflow-export":
        raise ValueError(
            "Unsupported XML structure. Expected a "
            "'tdf-workflow-export' root element."
        )

    payload_element = root.find("payload")
    if payload_element is None or not payload_element.text:
        raise ValueError("XML file is missing its workflow payload.")

    try:
        return json.loads(payload_element.text)
    except json.JSONDecodeError as exc:
        raise ValueError("XML workflow payload is invalid JSON.") from exc


def _normalize_definition(payload: Any) -> dict[str, Any]:
    """Accept the portable envelope or a raw workflow definition."""
    if not isinstance(payload, dict):
        raise ValueError("Workflow file must contain a JSON object.")

    if payload.get("format") == FORMAT_NAME:
        version = payload.get("format_version")
        if version != FORMAT_VERSION:
            raise ValueError(
                f"Unsupported workflow export version: {version!r}"
            )

        definition = payload.get("workflow_definition")
    elif "workflow_definition" in payload:
        # Reject unknown envelopes rather than silently misreading them.
        raise ValueError("Unsupported workflow export format.")
    else:
        # Also accept a raw workflow_json object from an older export.
        definition = payload

    if not isinstance(definition, dict):
        raise ValueError("Workflow definition must be a JSON object.")

    # Never let source metadata become the new database record.
    return definition


def parse_workflow_file(filename: str, data: bytes) -> dict[str, Any]:
    """Parse a supported uploaded file into canonical workflow_json."""
    if not data:
        raise ValueError("The uploaded file is empty.")

    if len(data) > MAX_FILE_SIZE:
        raise ValueError("File exceeds the 10 MB upload limit.")

    extension = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in SUPPORTED_IMPORT_FORMATS:
        raise ValueError(
            "Unsupported file type. Supported formats: "
            "JSON, TXT, YAML, XML, PDF, DOCX and XLSX."
        )

    if extension == ".xml":
        payload = _parse_xml(data)
    else:
        text = _read_document_text(data, extension)
        payload = _extract_json_or_yaml(text, extension)

    return _normalize_definition(payload)


def _xml_bytes(payload: dict[str, Any]) -> bytes:
    root = ET.Element("tdf-workflow-export")
    root.set("format_version", str(FORMAT_VERSION))
    element = ET.SubElement(root, "payload")
    element.text = json.dumps(payload, ensure_ascii=False)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def serialize_workflow_export(
    payload: dict[str, Any],
    export_format: str,
    workflow_name: str,
) -> tuple[bytes, str, str]:
    """Return (bytes, filename, media_type) for a supported format."""
    fmt = export_format.lower().lstrip(".")
    if fmt not in EXPORT_MEDIA_TYPES:
        raise ValueError(
            "Unsupported export format. Choose JSON, TXT, YAML, XML, "
            "PDF, DOCX or XLSX."
        )

    json_text = json.dumps(payload, indent=2, ensure_ascii=False)
    output = io.BytesIO()

    if fmt == "json":
        content = json_text.encode("utf-8")

    elif fmt == "txt":
        content = json_text.encode("utf-8")

    elif fmt in {"yaml", "yml"}:
        content = yaml.safe_dump(
            payload,
            allow_unicode=True,
            sort_keys=False,
        ).encode("utf-8")

    elif fmt == "xml":
        content = _xml_bytes(payload)

    elif fmt == "docx":
        document = Document()
        document.add_heading("TDF Workflow Export", level=1)
        document.add_paragraph(json_text)
        document.save(output)
        content = output.getvalue()

    elif fmt == "xlsx":
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Workflow Export"
        sheet["A1"] = json_text
        sheet.column_dimensions["A"].width = 100
        workbook.save(output)
        content = output.getvalue()

    else:  # PDF
        pdf = canvas.Canvas(output, pagesize=A4)
        width, height = A4
        text_object = pdf.beginText(40, height - 40)
        text_object.setFont("Courier", 7)
        for line in json_text.splitlines():
            # Wrap long JSON lines so the payload remains readable.
            for offset in range(0, max(len(line), 1), 90):
                text_object.textLine(line[offset:offset + 90])
                if text_object.getY() < 40:
                    pdf.drawText(text_object)
                    pdf.showPage()
                    text_object = pdf.beginText(40, height - 40)
                    text_object.setFont("Courier", 7)
        pdf.drawText(text_object)
        pdf.save()
        content = output.getvalue()

    safe_name = re.sub(
        r'[<>:"/\\|?*\x00-\x1f]',
        "_",
        workflow_name.strip(),
    )

    safe_name = safe_name.strip(" .") or "workflow"

    filename = f"{safe_name}.{fmt}"
    return content, filename, EXPORT_MEDIA_TYPES[fmt]

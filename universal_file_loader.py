import csv
import datetime
import email
import email.policy
import html.parser
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field

from .constants import (
    CSV_EXTENSIONS,
    HTML_EXTENSIONS,
    JSON_EXTENSIONS,
    OCR_IMAGE_EXTENSIONS,
    OPEN_DOCUMENT_EXTENSIONS,
    TEXT_EXTENSIONS,
)
from .path_utils import ensure_vendor_path, extract_path as shared_extract_path
from .schemas import ANY

ensure_vendor_path()
FIRST_BATCH_EXTENSIONS = (
    TEXT_EXTENSIONS
    | CSV_EXTENSIONS
    | JSON_EXTENSIONS
    | HTML_EXTENSIONS
    | {".pdf", ".docx", ".xlsx", ".pptx"}
)

RESERVED_EXTENSIONS = {}


class MissingDependencyError(RuntimeError):
    def __init__(self, package_name, install_hint):
        super().__init__(
            f"Missing optional dependency '{package_name}'. Install it to parse this file type: {install_hint}"
        )
        self.package_name = package_name
        self.install_hint = install_hint


class ExternalToolError(RuntimeError):
    def __init__(self, tool_name, install_hint):
        super().__init__(f"Missing external tool '{tool_name}'. {install_hint}")
        self.tool_name = tool_name
        self.install_hint = install_hint


@dataclass
class ParserResult:
    text: str = ""
    metadata: dict = field(default_factory=dict)
    sections: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def to_dict(self):
        return {
            "text": self.text,
            "metadata": self.metadata,
            "sections": self.sections,
            "tables": self.tables,
            "warnings": self.warnings,
        }


class ParserRegistry:
    def __init__(self):
        self._parsers = {}

    def register(self, extensions, parser):
        for extension in extensions:
            self._parsers[extension.lower()] = parser

    def get(self, extension):
        return self._parsers.get(extension.lower())

    def supported_extensions(self):
        return sorted(self._parsers)


class _HTMLTextExtractor(html.parser.HTMLParser):
    BLOCK_TAGS = {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }

    HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.sections = []
        self._skip_depth = 0
        self._current_heading = None
        self.title = None
        self._in_title = False
        self._title_parts = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in {"script", "style", "noscript"}:
            self._skip_depth += 1
            return
        if tag == "title":
            self._in_title = True
            self._title_parts = []
        if tag in self.HEADING_TAGS:
            self._current_heading = {"level": int(tag[1]), "text": ""}
        if tag in self.BLOCK_TAGS:
            self._newline()

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"script", "style", "noscript"} and self._skip_depth:
            self._skip_depth -= 1
            return
        if tag == "title" and self._in_title:
            self.title = " ".join("".join(self._title_parts).split())
            self._in_title = False
        if tag in self.HEADING_TAGS and self._current_heading:
            heading_text = " ".join(self._current_heading["text"].split())
            if heading_text:
                self.sections.append(
                    {
                        "type": "heading",
                        "level": self._current_heading["level"],
                        "title": heading_text,
                    }
                )
            self._current_heading = None
        if tag in self.BLOCK_TAGS:
            self._newline()

    def handle_data(self, data):
        if self._skip_depth:
            return
        if self._in_title:
            self._title_parts.append(data)
        if self._current_heading is not None:
            self._current_heading["text"] += data
        if data.strip():
            self.parts.append(data.strip())

    def _newline(self):
        if self.parts and self.parts[-1] != "\n":
            self.parts.append("\n")

    def get_text(self):
        text = " ".join(self.parts)
        lines = [" ".join(line.split()) for line in text.splitlines()]
        return "\n".join(line for line in lines if line).strip()


def _json_dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def _decode_bytes(raw):
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "big5", "latin-1"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8-replace"


def _read_text(path):
    raw = pathlib.Path(path).read_bytes()
    text, encoding = _decode_bytes(raw)
    return text, {"encoding": encoding, "bytes": len(raw)}


def _truncate_text(text, max_chars, warnings):
    if max_chars and max_chars > 0 and len(text) > max_chars:
        warnings.append(f"Text output truncated to {max_chars} characters.")
        return text[:max_chars]
    return text


def _extract_path(value):
    return shared_extract_path(value)


def _resolve_file_path(file_path=None, file=None):
    candidate = file_path.strip() if isinstance(file_path, str) else file_path
    if not candidate:
        candidate = _extract_path(file)
    if not candidate:
        raise FileNotFoundError("No file path was provided.")

    candidate = os.path.expandvars(os.path.expanduser(os.fspath(candidate).strip('"')))
    resolved_candidate = shared_extract_path(candidate)
    if resolved_candidate:
        candidate = resolved_candidate
    path = pathlib.Path(candidate)
    if not path.exists():
        raise FileNotFoundError(f"File does not exist: {candidate}")
    if not path.is_file():
        raise IsADirectoryError(f"Path is not a file: {candidate}")
    return path


def _metadata_for_path(path, extension, parser_name):
    try:
        size_bytes = path.stat().st_size
    except OSError:
        size_bytes = None
    return {
        "file_name": path.name,
        "file_path": str(path),
        "extension": extension,
        "size_bytes": size_bytes,
        "parser": parser_name,
        "status": "ok",
    }


def _text_sections_from_markdown(text):
    sections = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        level = len(stripped) - len(stripped.lstrip("#"))
        title = stripped[level:].strip()
        if title and 1 <= level <= 6:
            sections.append(
                {
                    "type": "heading",
                    "level": level,
                    "title": title,
                    "line": line_number,
                }
            )
    return sections


def _strip_namespace(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _extract_html_text(html_text):
    parser = _HTMLTextExtractor()
    parser.feed(html_text)
    return parser.get_text(), parser.sections, parser.title


def _table_from_rows(name, rows, row_limit):
    headers = rows[0] if rows else []
    data_rows = rows[1 : row_limit + 1] if headers else rows[:row_limit]
    return {
        "name": name,
        "headers": headers,
        "rows": data_rows,
        "row_count": max(0, len(rows) - 1) if headers else len(rows),
        "column_count": max((len(row) for row in rows), default=0),
        "truncated": len(rows) - 1 > row_limit if headers else len(rows) > row_limit,
    }


def _find_executable(names):
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    for env_name in ("SOFFICE_PATH", "LIBREOFFICE_PATH"):
        value = os.environ.get(env_name)
        if not value:
            continue
        path = pathlib.Path(value)
        candidates = [path]
        if path.is_dir():
            candidates.extend((path / "program" / "soffice.com", path / "program" / "soffice.exe"))
        for candidate in candidates:
            if candidate.exists():
                return os.fspath(candidate)
    common_paths = [
        r"D:\Software\LibreOffice\program\soffice.com",
        r"D:\Software\LibreOffice\program\soffice.exe",
        r"C:\Program Files\LibreOffice\program\soffice.com",
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.com",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ]
    for path in common_paths:
        if pathlib.Path(path).exists():
            return path
    return None


def _convert_with_libreoffice(path, target_format):
    executable = _find_executable(["soffice", "libreoffice"])
    if not executable:
        raise ExternalToolError(
            "LibreOffice",
            "Install LibreOffice and make 'soffice' available in PATH to parse legacy Office/WPS files.",
        )

    with tempfile.TemporaryDirectory() as tmpdir:
        profile_dir = pathlib.Path(tmpdir) / "lo-profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        command = [
            executable,
            "--headless",
            "--nologo",
            "--nodefault",
            "--nofirststartwizard",
            "--nolockcheck",
            f"-env:UserInstallation={profile_dir.as_uri()}",
            "--convert-to",
            target_format,
            "--outdir",
            tmpdir,
            str(path),
        ]
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            raise RuntimeError(f"LibreOffice conversion failed: {detail}")

        converted = list(pathlib.Path(tmpdir).glob(f"*.{target_format}"))
        if not converted:
            detail = (completed.stderr or completed.stdout or "").strip()
            raise RuntimeError(f"LibreOffice did not produce a .{target_format} file. {detail}")

        target_path = pathlib.Path(tempfile.gettempdir()) / f"{path.stem}_converted.{target_format}"
        target_path.write_bytes(converted[0].read_bytes())
    return target_path


def parse_text(path, context):
    text, metadata = _read_text(path)
    extension = path.suffix.lower()
    warnings = []
    text = _truncate_text(text, context["max_text_chars"], warnings)
    result = ParserResult(text=text, metadata=metadata, warnings=warnings)
    if extension == ".md":
        result.sections = _text_sections_from_markdown(text)
    return result


def parse_json(path, context):
    text, metadata = _read_text(path)
    warnings = []
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}") from error

    pretty = _json_dumps(data)
    result_text = _truncate_text(pretty, context["max_text_chars"], warnings)
    metadata["json_type"] = type(data).__name__
    if isinstance(data, dict):
        metadata["top_level_keys"] = list(data.keys())[:100]
    elif isinstance(data, list):
        metadata["item_count"] = len(data)
    return ParserResult(
        text=result_text,
        metadata=metadata,
        sections=[],
        tables=[],
        warnings=warnings,
    )


def parse_csv(path, context):
    text, metadata = _read_text(path)
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    sample = text[:4096]
    if path.suffix.lower() == ".csv":
        try:
            delimiter = csv.Sniffer().sniff(sample).delimiter
        except csv.Error:
            delimiter = ","

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = list(reader)
    row_limit = max(1, int(context["table_row_limit"]))
    headers = rows[0] if rows else []
    body_rows = rows[1 : row_limit + 1] if headers else rows[:row_limit]
    warnings = []
    if rows and len(rows) - 1 > row_limit:
        warnings.append(f"Table rows truncated to {row_limit} data rows.")

    table = {
        "name": path.stem,
        "headers": headers,
        "rows": body_rows,
        "row_count": max(0, len(rows) - 1) if headers else len(rows),
        "column_count": max((len(row) for row in rows), default=0),
        "truncated": len(rows) - 1 > row_limit if headers else len(rows) > row_limit,
    }
    metadata.update(
        {
            "delimiter": delimiter,
            "row_count": table["row_count"],
            "column_count": table["column_count"],
        }
    )
    normalized_text = "\n".join(delimiter.join(row) for row in rows)
    normalized_text = _truncate_text(normalized_text, context["max_text_chars"], warnings)
    return ParserResult(text=normalized_text, metadata=metadata, tables=[table], warnings=warnings)


def parse_html(path, context):
    text, metadata = _read_text(path)
    warnings = []
    extracted_text, sections, title = _extract_html_text(text)
    extracted_text = _truncate_text(extracted_text, context["max_text_chars"], warnings)
    if title:
        metadata["title"] = title
    return ParserResult(
        text=extracted_text,
        metadata=metadata,
        sections=sections,
        warnings=warnings,
    )


def parse_rtf(path, context):
    warnings = []
    try:
        from striprtf.striprtf import rtf_to_text
    except ImportError as error:
        raise MissingDependencyError("striprtf", "pip install striprtf") from error

    raw_text, metadata = _read_text(path)
    text = rtf_to_text(raw_text)
    text = _truncate_text(text, context["max_text_chars"], warnings)
    return ParserResult(text=text, metadata=metadata, warnings=warnings)


def parse_xml(path, context):
    warnings = []
    text, metadata = _read_text(path)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        raise RuntimeError(f"Invalid XML: {error}") from error

    sections = []
    text_parts = []
    tag_counts = {}
    for index, element in enumerate(root.iter()):
        tag = _strip_namespace(element.tag)
        tag_counts[tag] = tag_counts.get(tag, 0) + 1
        element_text = " ".join("".join(element.itertext()).split())
        if element_text:
            text_parts.append(f"[{tag}] {element_text}")
        if index == 0 or tag.lower() in {"title", "heading", "h1", "h2", "section"}:
            sections.append(
                {
                    "type": "xml_element",
                    "tag": tag,
                    "text": element_text[:200],
                    "index": index,
                }
            )

    metadata.update(
        {
            "root_tag": _strip_namespace(root.tag),
            "element_count": sum(tag_counts.values()),
            "tag_counts": tag_counts,
        }
    )
    extracted = _truncate_text("\n".join(text_parts), context["max_text_chars"], warnings)
    return ParserResult(text=extracted, metadata=metadata, sections=sections, warnings=warnings)


def parse_yaml(path, context):
    warnings = []
    text, metadata = _read_text(path)
    try:
        import yaml
    except ImportError as error:
        raise MissingDependencyError("PyYAML", "pip install PyYAML") from error

    data = yaml.safe_load(text)
    rendered = _json_dumps(data)
    rendered = _truncate_text(rendered, context["max_text_chars"], warnings)
    metadata["yaml_type"] = type(data).__name__
    if isinstance(data, dict):
        metadata["top_level_keys"] = list(data.keys())[:100]
    return ParserResult(text=rendered, metadata=metadata, warnings=warnings)


def parse_subtitle(path, context):
    warnings = []
    text, metadata = _read_text(path)
    extension = path.suffix.lower()
    entries = []
    current = {"index": None, "time": None, "text": []}

    for raw_line in text.splitlines():
        line = raw_line.strip("\ufeff").strip()
        if not line:
            if current["time"] or current["text"]:
                entries.append(
                    {
                        "index": current["index"],
                        "time": current["time"],
                        "text": "\n".join(current["text"]).strip(),
                    }
                )
            current = {"index": None, "time": None, "text": []}
            continue
        if extension == ".vtt" and line.upper().startswith("WEBVTT"):
            continue
        if re.fullmatch(r"\d+", line) and current["time"] is None and not current["text"]:
            current["index"] = int(line)
        elif "-->" in line:
            current["time"] = line
        else:
            current["text"].append(line)
    if current["time"] or current["text"]:
        entries.append(
            {
                "index": current["index"],
                "time": current["time"],
                "text": "\n".join(current["text"]).strip(),
            }
        )

    rendered = "\n".join(entry["text"] for entry in entries if entry["text"])
    rendered = _truncate_text(rendered, context["max_text_chars"], warnings)
    metadata["cue_count"] = len(entries)
    return ParserResult(text=rendered, metadata=metadata, sections=entries, warnings=warnings)


def _ocr_image_object(image):
    try:
        import pytesseract
    except ImportError as error:
        raise MissingDependencyError(
            "pytesseract",
            "pip install pytesseract, then install the Tesseract OCR engine.",
        ) from error

    try:
        return pytesseract.image_to_string(image)
    except pytesseract.pytesseract.TesseractNotFoundError as error:
        raise ExternalToolError(
            "Tesseract OCR",
            "Install Tesseract OCR and make 'tesseract' available in PATH.",
        ) from error


def _ocr_pdf_pages(path, warnings, max_pages=20):
    try:
        import pypdfium2 as pdfium
    except ImportError:
        warnings.append(
            "PDF has no embedded text. Install pypdfium2 plus pytesseract and Tesseract OCR to enable scanned PDF OCR."
        )
        return ""

    document = None
    try:
        document = pdfium.PdfDocument(str(path))
        page_count = len(document)
        rendered_text = []
        for page_index in range(min(page_count, max_pages)):
            page = document[page_index]
            try:
                bitmap = page.render(scale=2).to_pil()
                page_text = _ocr_image_object(bitmap).strip()
                if page_text:
                    rendered_text.append(f"[OCR Page {page_index + 1}]\n{page_text}")
            finally:
                if hasattr(page, "close"):
                    page.close()
        if page_count > max_pages:
            warnings.append(f"Scanned PDF OCR limited to the first {max_pages} pages.")
        return "\n\n".join(rendered_text)
    except (MissingDependencyError, ExternalToolError):
        raise
    except Exception as error:
        warnings.append(f"Scanned PDF OCR failed: {error}")
        return ""
    finally:
        if document is not None and hasattr(document, "close"):
            document.close()


def parse_odt(path, context):
    warnings = []
    try:
        from odf import teletype, text
        from odf.opendocument import load
    except ImportError as error:
        raise MissingDependencyError("odfpy", "pip install odfpy") from error

    document = load(str(path))
    paragraphs = []
    sections = []
    for index, node in enumerate(document.getElementsByType(text.P)):
        value = teletype.extractText(node).strip()
        if value:
            paragraphs.append(value)
    for index, node in enumerate(document.getElementsByType(text.H)):
        title = teletype.extractText(node).strip()
        if title:
            sections.append(
                {
                    "type": "heading",
                    "index": index,
                    "title": title,
                    "level": node.getAttribute("outlinelevel"),
                }
            )
    metadata = {"paragraph_count": len(paragraphs), "heading_count": len(sections)}
    rendered = _truncate_text("\n".join(paragraphs), context["max_text_chars"], warnings)
    return ParserResult(text=rendered, metadata=metadata, sections=sections, warnings=warnings)


def parse_ods(path, context):
    warnings = []
    try:
        from odf import table as odf_table
        from odf import teletype
        from odf.opendocument import load
    except ImportError as error:
        raise MissingDependencyError("odfpy", "pip install odfpy") from error

    document = load(str(path))
    row_limit = max(1, int(context["table_row_limit"]))
    tables = []
    text_parts = []
    for sheet_index, sheet in enumerate(document.spreadsheet.getElementsByType(odf_table.Table)):
        sheet_name = sheet.getAttribute("name") or f"sheet_{sheet_index + 1}"
        rows = []
        for row in sheet.getElementsByType(odf_table.TableRow):
            repeated_rows = int(row.getAttribute("numberrowsrepeated") or 1)
            values = []
            for cell in row.getElementsByType(odf_table.TableCell):
                repeated_cols = int(cell.getAttribute("numbercolumnsrepeated") or 1)
                value = teletype.extractText(cell).strip()
                values.extend([value] * repeated_cols)
            for _ in range(min(repeated_rows, row_limit + 1)):
                rows.append(values)
        table = _table_from_rows(sheet_name, rows, row_limit)
        if table["truncated"]:
            warnings.append(f"ODS sheet '{sheet_name}' rows truncated to {row_limit}.")
        tables.append(table)
        text_parts.append(f"[Sheet: {sheet_name}]")
        text_parts.extend("\t".join(row) for row in rows[: row_limit + 1])

    metadata = {"sheet_count": len(tables), "sheet_names": [table["name"] for table in tables]}
    rendered = _truncate_text("\n".join(text_parts), context["max_text_chars"], warnings)
    sections = [{"type": "sheet", "name": table["name"]} for table in tables]
    return ParserResult(text=rendered, metadata=metadata, sections=sections, tables=tables, warnings=warnings)


def parse_odp(path, context):
    warnings = []
    try:
        from odf import draw, teletype, text
        from odf.opendocument import load
    except ImportError as error:
        raise MissingDependencyError("odfpy", "pip install odfpy") from error

    document = load(str(path))
    slides = document.getElementsByType(draw.Page)
    sections = []
    text_parts = []
    for slide_index, slide in enumerate(slides):
        slide_texts = []
        for paragraph in slide.getElementsByType(text.P):
            value = teletype.extractText(paragraph).strip()
            if value:
                slide_texts.append(value)
        slide_text = "\n".join(slide_texts)
        text_parts.append(f"[Slide {slide_index + 1}]\n{slide_text}")
        sections.append(
            {
                "type": "slide",
                "index": slide_index,
                "slide_number": slide_index + 1,
                "text_length": len(slide_text),
            }
        )
    metadata = {"slide_count": len(slides)}
    rendered = _truncate_text("\n\n".join(text_parts), context["max_text_chars"], warnings)
    return ParserResult(text=rendered, metadata=metadata, sections=sections, warnings=warnings)


def parse_epub(path, context):
    warnings = []
    try:
        import ebooklib
        from ebooklib import epub
    except ImportError as error:
        raise MissingDependencyError("EbookLib", "pip install EbookLib") from error

    book = epub.read_epub(str(path))
    text_parts = []
    sections = []
    document_items = list(book.get_items_of_type(ebooklib.ITEM_DOCUMENT))
    for index, item in enumerate(document_items):
        html_text = item.get_content().decode("utf-8", errors="replace")
        item_text, item_sections, title = _extract_html_text(html_text)
        if item_text:
            label = title or item.get_name()
            text_parts.append(f"[{label}]\n{item_text}")
        sections.append(
            {
                "type": "epub_document",
                "index": index,
                "name": item.get_name(),
                "title": title,
                "section_count": len(item_sections),
            }
        )
    metadata = {
        "title": book.get_metadata("DC", "title"),
        "creator": book.get_metadata("DC", "creator"),
        "document_count": len(document_items),
    }
    rendered = _truncate_text("\n\n".join(text_parts), context["max_text_chars"], warnings)
    return ParserResult(text=rendered, metadata=metadata, sections=sections, warnings=warnings)


def parse_pdf(path, context):
    warnings = []
    try:
        from pypdf import PdfReader
    except ImportError:
        try:
            from PyPDF2 import PdfReader
        except ImportError as error:
            raise MissingDependencyError("pypdf", "pip install pypdf") from error

    reader = PdfReader(str(path))
    page_texts = []
    sections = []
    for page_index, page in enumerate(reader.pages):
        page_text = page.extract_text() or ""
        if page_text:
            page_texts.append(page_text)
            sections.append(
                {
                    "type": "page",
                    "index": page_index,
                    "page_number": page_index + 1,
                    "text_length": len(page_text),
                }
            )
    text = "\n\n".join(page_texts)
    if not text.strip():
        try:
            text = _ocr_pdf_pages(path, warnings)
        except MissingDependencyError as error:
            warnings.append(str(error))
        except ExternalToolError as error:
            warnings.append(str(error))
    text = _truncate_text(text, context["max_text_chars"], warnings)
    metadata = {"page_count": len(reader.pages)}
    encrypted = getattr(reader, "is_encrypted", False)
    if encrypted:
        metadata["encrypted"] = True
        warnings.append("PDF is encrypted; text extraction may be incomplete.")
    return ParserResult(text=text, metadata=metadata, sections=sections, warnings=warnings)


def parse_docx(path, context):
    warnings = []
    try:
        import docx
    except ImportError as error:
        raise MissingDependencyError("python-docx", "pip install python-docx") from error

    document = docx.Document(str(path))
    paragraphs = [paragraph.text for paragraph in document.paragraphs if paragraph.text]
    sections = []
    for index, paragraph in enumerate(document.paragraphs):
        style_name = getattr(paragraph.style, "name", "") if paragraph.style else ""
        if paragraph.text and style_name.lower().startswith("heading"):
            sections.append(
                {
                    "type": "heading",
                    "index": index,
                    "style": style_name,
                    "title": paragraph.text,
                }
            )

    tables = []
    row_limit = max(1, int(context["table_row_limit"]))
    for table_index, table in enumerate(document.tables):
        rows = [[cell.text for cell in row.cells] for row in table.rows]
        headers = rows[0] if rows else []
        data_rows = rows[1 : row_limit + 1] if headers else rows[:row_limit]
        if rows and len(rows) - 1 > row_limit:
            warnings.append(f"DOCX table {table_index + 1} rows truncated to {row_limit}.")
        tables.append(
            {
                "name": f"table_{table_index + 1}",
                "headers": headers,
                "rows": data_rows,
                "row_count": max(0, len(rows) - 1) if headers else len(rows),
                "column_count": max((len(row) for row in rows), default=0),
                "truncated": len(rows) - 1 > row_limit if headers else len(rows) > row_limit,
            }
        )

    core = document.core_properties
    metadata = {
        "paragraph_count": len(document.paragraphs),
        "table_count": len(document.tables),
        "author": core.author,
        "title": core.title,
        "subject": core.subject,
        "created": core.created,
        "modified": core.modified,
    }
    text = _truncate_text("\n".join(paragraphs), context["max_text_chars"], warnings)
    return ParserResult(text=text, metadata=metadata, sections=sections, tables=tables, warnings=warnings)


def _normalize_cell(value):
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    return value


def parse_xlsx(path, context):
    warnings = []
    try:
        import openpyxl
    except ImportError as error:
        raise MissingDependencyError("openpyxl", "pip install openpyxl") from error

    workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    row_limit = max(1, int(context["table_row_limit"]))
    sections = []
    tables = []
    text_parts = []
    try:
        for sheet in workbook.worksheets:
            sections.append(
                {
                    "type": "sheet",
                    "name": sheet.title,
                    "max_row": sheet.max_row,
                    "max_column": sheet.max_column,
                }
            )
            rows = []
            for row in sheet.iter_rows(values_only=True):
                rows.append([_normalize_cell(cell) for cell in row])
            headers = rows[0] if rows else []
            data_rows = rows[1 : row_limit + 1] if headers else rows[:row_limit]
            if rows and len(rows) - 1 > row_limit:
                warnings.append(f"XLSX sheet '{sheet.title}' rows truncated to {row_limit}.")
            tables.append(
                {
                    "name": sheet.title,
                    "headers": headers,
                    "rows": data_rows,
                    "row_count": max(0, len(rows) - 1) if headers else len(rows),
                    "column_count": max((len(row) for row in rows), default=0),
                    "truncated": len(rows) - 1 > row_limit if headers else len(rows) > row_limit,
                }
            )
            rendered_rows = rows[: row_limit + 1]
            text_parts.append(f"[Sheet: {sheet.title}]")
            text_parts.extend(
                "\t".join("" if cell is None else str(cell) for cell in row)
                for row in rendered_rows
            )
    finally:
        workbook.close()

    metadata = {"sheet_count": len(sections), "sheet_names": [item["name"] for item in sections]}
    text = _truncate_text("\n".join(text_parts), context["max_text_chars"], warnings)
    return ParserResult(text=text, metadata=metadata, sections=sections, tables=tables, warnings=warnings)


def parse_pptx(path, context):
    warnings = []
    try:
        import pptx
    except ImportError as error:
        raise MissingDependencyError("python-pptx", "pip install python-pptx") from error

    presentation = pptx.Presentation(str(path))
    sections = []
    tables = []
    text_parts = []
    row_limit = max(1, int(context["table_row_limit"]))
    for slide_index, slide in enumerate(presentation.slides):
        slide_texts = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                shape_text = "\n".join(
                    paragraph.text
                    for paragraph in shape.text_frame.paragraphs
                    if paragraph.text
                )
                if shape_text:
                    slide_texts.append(shape_text)
            if getattr(shape, "has_table", False):
                rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
                headers = rows[0] if rows else []
                data_rows = rows[1 : row_limit + 1] if headers else rows[:row_limit]
                if rows and len(rows) - 1 > row_limit:
                    warnings.append(f"PPTX slide {slide_index + 1} table rows truncated to {row_limit}.")
                tables.append(
                    {
                        "name": f"slide_{slide_index + 1}_table_{len(tables) + 1}",
                        "slide_number": slide_index + 1,
                        "headers": headers,
                        "rows": data_rows,
                        "row_count": max(0, len(rows) - 1) if headers else len(rows),
                        "column_count": max((len(row) for row in rows), default=0),
                        "truncated": len(rows) - 1 > row_limit if headers else len(rows) > row_limit,
                    }
                )
        slide_text = "\n".join(slide_texts).strip()
        text_parts.append(f"[Slide {slide_index + 1}]\n{slide_text}")
        sections.append(
            {
                "type": "slide",
                "index": slide_index,
                "slide_number": slide_index + 1,
                "text_length": len(slide_text),
            }
        )

    metadata = {"slide_count": len(presentation.slides), "table_count": len(tables)}
    text = _truncate_text("\n\n".join(text_parts), context["max_text_chars"], warnings)
    return ParserResult(text=text, metadata=metadata, sections=sections, tables=tables, warnings=warnings)


def parse_xls(path, context):
    warnings = []
    try:
        import xlrd
    except ImportError as error:
        raise MissingDependencyError("xlrd", "pip install xlrd") from error

    workbook = xlrd.open_workbook(str(path), on_demand=True)
    row_limit = max(1, int(context["table_row_limit"]))
    sections = []
    tables = []
    text_parts = []
    try:
        for sheet in workbook.sheets():
            rows = []
            for row_index in range(sheet.nrows):
                rows.append([_normalize_cell(sheet.cell_value(row_index, col_index)) for col_index in range(sheet.ncols)])
            table = _table_from_rows(sheet.name, rows, row_limit)
            if table["truncated"]:
                warnings.append(f"XLS sheet '{sheet.name}' rows truncated to {row_limit}.")
            tables.append(table)
            sections.append(
                {
                    "type": "sheet",
                    "name": sheet.name,
                    "max_row": sheet.nrows,
                    "max_column": sheet.ncols,
                }
            )
            text_parts.append(f"[Sheet: {sheet.name}]")
            text_parts.extend(
                "\t".join("" if cell is None else str(cell) for cell in row)
                for row in rows[: row_limit + 1]
            )
    finally:
        workbook.release_resources()

    metadata = {"sheet_count": len(sections), "sheet_names": [item["name"] for item in sections]}
    text = _truncate_text("\n".join(text_parts), context["max_text_chars"], warnings)
    return ParserResult(text=text, metadata=metadata, sections=sections, tables=tables, warnings=warnings)


def parse_xlsb(path, context):
    warnings = []
    try:
        from pyxlsb import open_workbook
    except ImportError as error:
        raise MissingDependencyError("pyxlsb", "pip install pyxlsb") from error

    row_limit = max(1, int(context["table_row_limit"]))
    sections = []
    tables = []
    text_parts = []
    with open_workbook(str(path)) as workbook:
        for sheet_name in workbook.sheets:
            with workbook.get_sheet(sheet_name) as sheet:
                rows = [[_normalize_cell(cell.v) for cell in row] for row in sheet.rows()]
            table = _table_from_rows(sheet_name, rows, row_limit)
            if table["truncated"]:
                warnings.append(f"XLSB sheet '{sheet_name}' rows truncated to {row_limit}.")
            tables.append(table)
            sections.append(
                {
                    "type": "sheet",
                    "name": sheet_name,
                    "row_count": len(rows),
                    "column_count": table["column_count"],
                }
            )
            text_parts.append(f"[Sheet: {sheet_name}]")
            text_parts.extend(
                "\t".join("" if cell is None else str(cell) for cell in row)
                for row in rows[: row_limit + 1]
            )

    metadata = {"sheet_count": len(sections), "sheet_names": [item["name"] for item in sections]}
    text = _truncate_text("\n".join(text_parts), context["max_text_chars"], warnings)
    return ParserResult(text=text, metadata=metadata, sections=sections, tables=tables, warnings=warnings)


def parse_eml(path, context):
    warnings = []
    raw = pathlib.Path(path).read_bytes()
    message = email.message_from_bytes(raw, policy=email.policy.default)
    body_parts = []
    attachments = []
    for part in message.walk():
        disposition = part.get_content_disposition()
        content_type = part.get_content_type()
        if disposition == "attachment":
            attachments.append(
                {
                    "filename": part.get_filename(),
                    "content_type": content_type,
                    "size_bytes": len(part.get_payload(decode=True) or b""),
                }
            )
            continue
        if content_type == "text/plain":
            body_parts.append(part.get_content())
        elif content_type == "text/html" and not body_parts:
            html_text = part.get_content()
            body_text, _, _ = _extract_html_text(html_text)
            body_parts.append(body_text)

    metadata = {
        "subject": message.get("subject"),
        "from": message.get("from"),
        "to": message.get("to"),
        "date": message.get("date"),
        "attachment_count": len(attachments),
        "attachments": attachments,
        "bytes": len(raw),
    }
    text = _truncate_text("\n\n".join(part.strip() for part in body_parts if part.strip()), context["max_text_chars"], warnings)
    return ParserResult(text=text, metadata=metadata, warnings=warnings)


def parse_msg(path, context):
    warnings = []
    try:
        import extract_msg
    except ImportError as error:
        raise MissingDependencyError("extract-msg", "pip install extract-msg") from error

    message = extract_msg.Message(str(path))
    attachments = []
    for attachment in message.attachments:
        attachments.append(
            {
                "filename": getattr(attachment, "longFilename", None) or getattr(attachment, "shortFilename", None),
                "size_bytes": len(getattr(attachment, "data", b"") or b""),
            }
        )
    metadata = {
        "subject": message.subject,
        "from": message.sender,
        "to": message.to,
        "date": message.date,
        "attachment_count": len(attachments),
        "attachments": attachments,
    }
    text = _truncate_text(message.body or "", context["max_text_chars"], warnings)
    return ParserResult(text=text, metadata=metadata, warnings=warnings)


def parse_image_ocr(path, context):
    warnings = []
    try:
        from PIL import Image
    except ImportError as error:
        raise MissingDependencyError("Pillow", "pip install Pillow") from error

    with Image.open(path) as image:
        metadata = {
            "width": image.width,
            "height": image.height,
            "mode": image.mode,
            "format": image.format,
        }
        text = _ocr_image_object(image)
    text = _truncate_text(text, context["max_text_chars"], warnings)
    return ParserResult(text=text, metadata=metadata, warnings=warnings)


def parse_legacy_word(path, context):
    converted = _convert_with_libreoffice(path, "docx")
    result = parse_docx(converted, context)
    result.metadata["conversion"] = {
        "source_extension": path.suffix.lower(),
        "converted_extension": ".docx",
        "tool": "LibreOffice",
    }
    return result


def parse_legacy_spreadsheet(path, context):
    converted = _convert_with_libreoffice(path, "xlsx")
    result = parse_xlsx(converted, context)
    result.metadata["conversion"] = {
        "source_extension": path.suffix.lower(),
        "converted_extension": ".xlsx",
        "tool": "LibreOffice",
    }
    return result


def parse_legacy_presentation(path, context):
    converted = _convert_with_libreoffice(path, "pptx")
    result = parse_pptx(converted, context)
    result.metadata["conversion"] = {
        "source_extension": path.suffix.lower(),
        "converted_extension": ".pptx",
        "tool": "LibreOffice",
    }
    return result


PARSER_REGISTRY = ParserRegistry()
PARSER_REGISTRY.register(TEXT_EXTENSIONS, parse_text)
PARSER_REGISTRY.register(JSON_EXTENSIONS, parse_json)
PARSER_REGISTRY.register(CSV_EXTENSIONS, parse_csv)
PARSER_REGISTRY.register(HTML_EXTENSIONS, parse_html)
PARSER_REGISTRY.register({".rtf"}, parse_rtf)
PARSER_REGISTRY.register({".xml"}, parse_xml)
PARSER_REGISTRY.register({".yaml", ".yml"}, parse_yaml)
PARSER_REGISTRY.register({".srt", ".vtt"}, parse_subtitle)
PARSER_REGISTRY.register({".odt"}, parse_odt)
PARSER_REGISTRY.register({".ods"}, parse_ods)
PARSER_REGISTRY.register({".odp"}, parse_odp)
PARSER_REGISTRY.register({".epub"}, parse_epub)
PARSER_REGISTRY.register({".pdf"}, parse_pdf)
PARSER_REGISTRY.register({".docx"}, parse_docx)
PARSER_REGISTRY.register({".xlsx", ".xlsm"}, parse_xlsx)
PARSER_REGISTRY.register({".pptx"}, parse_pptx)
PARSER_REGISTRY.register({".xls"}, parse_xls)
PARSER_REGISTRY.register({".xlsb"}, parse_xlsb)
PARSER_REGISTRY.register({".eml"}, parse_eml)
PARSER_REGISTRY.register({".msg"}, parse_msg)
PARSER_REGISTRY.register(OCR_IMAGE_EXTENSIONS, parse_image_ocr)
PARSER_REGISTRY.register({".doc", ".wps"}, parse_legacy_word)
PARSER_REGISTRY.register({".et"}, parse_legacy_spreadsheet)
PARSER_REGISTRY.register({".ppt", ".dps"}, parse_legacy_presentation)


def _success_result(path, extension, parser, parser_result):
    parser_name = getattr(parser, "__name__", parser.__class__.__name__)
    metadata = _metadata_for_path(path, extension, parser_name)
    metadata.update(parser_result.metadata)
    metadata["supported_extensions"] = PARSER_REGISTRY.supported_extensions()
    parser_result.metadata = metadata
    return parser_result.to_dict()


def _error_result(file_path, extension, message, status="error", warnings=None):
    return {
        "text": f"ERROR: {message}",
        "metadata": {
            "file_path": file_path,
            "extension": extension,
            "status": status,
        },
        "sections": [],
        "tables": [],
        "warnings": warnings or [message],
    }


def load_universal_file(file_path=None, file=None, max_text_chars=200000, table_row_limit=500):
    path = None
    extension = ""
    try:
        path = _resolve_file_path(file_path=file_path, file=file)
        extension = path.suffix.lower()
        parser = PARSER_REGISTRY.get(extension)
        if parser is None:
            if extension in RESERVED_EXTENSIONS:
                batch = RESERVED_EXTENSIONS[extension]
                raise NotImplementedError(
                    f"Extension '{extension}' is reserved for {batch}, but its parser is not implemented yet."
                )
            raise NotImplementedError(
                f"Unsupported extension '{extension}'. Supported now: {', '.join(PARSER_REGISTRY.supported_extensions())}"
            )

        context = {
            "max_text_chars": int(max_text_chars),
            "table_row_limit": int(table_row_limit),
        }
        parser_result = parser(path, context)
        return _success_result(path, extension, parser, parser_result)
    except MissingDependencyError as error:
        target = str(path) if path is not None else file_path
        return _error_result(
            target,
            extension,
            str(error),
            status="missing_dependency",
        )
    except ExternalToolError as error:
        target = str(path) if path is not None else file_path
        return _error_result(
            target,
            extension,
            str(error),
            status="missing_external_tool",
        )
    except Exception as error:
        target = str(path) if path is not None else file_path
        return _error_result(target, extension, str(error))


class UniversalFileLoader:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "uploaded_file": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": False,
                    },
                ),
                "advanced_file_path": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": False,
                    },
                ),
                "max_text_chars": (
                    "INT",
                    {
                        "default": 200000,
                        "min": 1000,
                        "max": 2000000,
                        "step": 1000,
                    },
                ),
                "table_row_limit": (
                    "INT",
                    {
                        "default": 500,
                        "min": 1,
                        "max": 20000,
                        "step": 1,
                    },
                ),
            },
            "optional": {
                "file": (ANY, {"forceInput": True}),
            },
        }

    RETURN_TYPES = (ANY, "STRING", "STRING", "STRING")
    RETURN_NAMES = ("file", "text", "structured_json", "metadata_json")
    FUNCTION = "load"
    CATEGORY = "loaders/document"

    def load(self, uploaded_file, advanced_file_path, max_text_chars, table_row_limit, file=None):
        selected_path = uploaded_file or advanced_file_path
        result = load_universal_file(
            file_path=selected_path,
            file=file,
            max_text_chars=max_text_chars,
            table_row_limit=table_row_limit,
        )
        text = result.get("text", "")
        structured_json = _json_dumps(result)
        metadata_json = _json_dumps(result.get("metadata", {}))
        file_payload = {
            "type": "universal_file_loader_result",
            "path": result.get("metadata", {}).get("file_path") or selected_path,
            "text": text,
            "structured_json": structured_json,
            "metadata": result.get("metadata", {}),
            "warnings": result.get("warnings", []),
        }
        return (file_payload, text, structured_json, metadata_json)

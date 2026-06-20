import importlib.util
import json
import os
import pathlib
import shutil
import sys

from .constants import DEFAULT_OLLAMA_URL
from .ollama_client import normalize_base_url, request_json
from .path_utils import ensure_vendor_path


ensure_vendor_path()


PYTHON_DEPENDENCIES = {
    "Pillow": "PIL",
    "numpy": "numpy",
    "PyAV": "av",
    "OpenCV": "cv2",
    "pypdf": "pypdf",
    "python-docx": "docx",
    "openpyxl": "openpyxl",
    "python-pptx": "pptx",
    "BeautifulSoup4": "bs4",
    "PyYAML": "yaml",
    "odfpy": "odf",
    "EbookLib": "ebooklib",
    "extract-msg": "extract_msg",
    "pytesseract": "pytesseract",
    "xlrd": "xlrd",
    "pyxlsb": "pyxlsb",
    "striprtf": "striprtf",
    "faster-whisper": "faster_whisper",
    "openai-whisper": "whisper",
}


def _libreoffice_candidates():
    candidates = []
    for env_name in ("SOFFICE_PATH", "LIBREOFFICE_PATH"):
        value = os.environ.get(env_name)
        if value:
            path = pathlib.Path(value)
            if path.is_dir():
                candidates.extend((path / "program" / "soffice.com", path / "program" / "soffice.exe"))
            candidates.append(path)
    candidates.extend(
        (
            pathlib.Path(r"D:\Software\LibreOffice\program\soffice.com"),
            pathlib.Path(r"D:\Software\LibreOffice\program\soffice.exe"),
            pathlib.Path(r"C:\Program Files\LibreOffice\program\soffice.com"),
            pathlib.Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
            pathlib.Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.com"),
            pathlib.Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        )
    )
    return candidates


def _dependency_status():
    return {
        name: {
            "module": module,
            "available": importlib.util.find_spec(module) is not None,
        }
        for name, module in PYTHON_DEPENDENCIES.items()
    }


def _first_existing(paths):
    for path in paths:
        if pathlib.Path(path).exists():
            return path
    return None


def _tool_status():
    libreoffice = shutil.which("soffice") or shutil.which("libreoffice") or _first_existing(_libreoffice_candidates())
    ffmpeg = shutil.which("ffmpeg") or _first_existing(
        (
            pathlib.Path(sys.executable).resolve().parent / "ffmpeg.exe",
            pathlib.Path(sys.executable).resolve().parent / "ffmpeg",
        )
    )
    return {
        "libreoffice": {
            "available": bool(libreoffice),
            "path": libreoffice,
            "purpose": "Legacy Office and WPS conversion",
        },
        "tesseract": {
            "available": bool(shutil.which("tesseract")),
            "path": shutil.which("tesseract"),
            "purpose": "Image OCR and scanned PDF OCR",
        },
        "ffmpeg": {
            "available": bool(ffmpeg),
            "path": str(ffmpeg) if ffmpeg else None,
            "purpose": "Optional media conversion/transcoding",
        },
    }


def _ollama_status(base_url):
    try:
        data = request_json(base_url, "/api/tags", timeout=3)
        models = []
        for item in data.get("models", []):
            name = item.get("name") or item.get("model")
            if name:
                models.append(name)
        return {
            "available": True,
            "base_url": normalize_base_url(base_url),
            "models": sorted(set(models)),
        }
    except Exception as error:
        return {
            "available": False,
            "base_url": normalize_base_url(base_url),
            "error": str(error),
        }


def diagnose_environment(ollama_url=DEFAULT_OLLAMA_URL):
    dependencies = _dependency_status()
    tools = _tool_status()
    warnings = []

    if not dependencies["PyAV"]["available"] and not dependencies["OpenCV"]["available"]:
        warnings.append("Video file analysis needs PyAV or OpenCV.")
    if not tools["tesseract"]["available"]:
        warnings.append("Tesseract is missing; image OCR and scanned PDF OCR will report missing_external_tool.")
    if not tools["libreoffice"]["available"]:
        warnings.append("LibreOffice is missing; legacy Office and WPS conversion will report missing_external_tool.")
    if not dependencies["faster-whisper"]["available"] and not dependencies["openai-whisper"]["available"]:
        warnings.append("Whisper is missing; audio transcription needs sidecar transcript files or metadata-only fallback.")

    return {
        "python_dependencies": dependencies,
        "external_tools": tools,
        "ollama": _ollama_status(ollama_url),
        "warnings": warnings,
    }


def format_environment_report(report):
    lines = ["Universal File Loader Environment Report", ""]
    lines.append("[Python dependencies]")
    for name, item in report["python_dependencies"].items():
        mark = "OK" if item["available"] else "MISSING"
        lines.append(f"- {name} ({item['module']}): {mark}")
    lines.append("")
    lines.append("[External tools]")
    for name, item in report["external_tools"].items():
        mark = "OK" if item["available"] else "MISSING"
        path = f" - {item['path']}" if item.get("path") else ""
        lines.append(f"- {name}: {mark}{path}")
    lines.append("")
    ollama = report["ollama"]
    lines.append("[Ollama]")
    lines.append(f"- URL: {ollama['base_url']}")
    lines.append(f"- Available: {'OK' if ollama['available'] else 'MISSING'}")
    if ollama.get("models"):
        lines.append("- Models: " + ", ".join(ollama["models"]))
    if ollama.get("error"):
        lines.append("- Error: " + ollama["error"])
    if report["warnings"]:
        lines.append("")
        lines.append("[Warnings]")
        lines.extend(f"- {warning}" for warning in report["warnings"])
    return "\n".join(lines)


def environment_json(report):
    return json.dumps(report, ensure_ascii=False, indent=2)

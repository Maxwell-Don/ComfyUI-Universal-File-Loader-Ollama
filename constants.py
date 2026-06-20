import os


DEFAULT_OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
DEFAULT_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2")

TEXT_EXTENSIONS = {".txt", ".md"}
CSV_EXTENSIONS = {".csv", ".tsv"}
JSON_EXTENSIONS = {".json"}
HTML_EXTENSIONS = {".html", ".htm"}
OFFICE_EXTENSIONS = {
    ".docx",
    ".xlsx",
    ".xlsm",
    ".pptx",
    ".doc",
    ".xls",
    ".ppt",
    ".wps",
    ".et",
    ".dps",
    ".xlsb",
}
OPEN_DOCUMENT_EXTENSIONS = {".odt", ".ods", ".odp"}
STRUCTURED_DOCUMENT_EXTENSIONS = {
    ".rtf",
    ".xml",
    ".yaml",
    ".yml",
    ".epub",
    ".srt",
    ".vtt",
    ".eml",
    ".msg",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff", ".tif"}
OCR_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".tiff", ".tif"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".wmv", ".flv"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg", ".opus", ".wma"}
TRANSCRIPT_EXTENSIONS = {".txt", ".srt", ".vtt"}

DOCUMENT_EXTENSIONS = (
    TEXT_EXTENSIONS
    | CSV_EXTENSIONS
    | JSON_EXTENSIONS
    | HTML_EXTENSIONS
    | OFFICE_EXTENSIONS
    | OPEN_DOCUMENT_EXTENSIONS
    | STRUCTURED_DOCUMENT_EXTENSIONS
    | {".pdf"}
    | OCR_IMAGE_EXTENSIONS
)
SUPPORTED_UPLOAD_EXTENSIONS = DOCUMENT_EXTENSIONS

UPLOAD_EXTENSION_GROUPS = {
    "document": sorted(DOCUMENT_EXTENSIONS),
}

PATH_KEYS = ("path", "file", "filename", "full_path", "filepath", "video", "audio")

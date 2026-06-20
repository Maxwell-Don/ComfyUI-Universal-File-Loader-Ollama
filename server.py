import os
import pathlib
import re
import time

from aiohttp import web

from .constants import SUPPORTED_UPLOAD_EXTENSIONS, UPLOAD_EXTENSION_GROUPS

try:
    import folder_paths
    from server import PromptServer
except Exception:
    folder_paths = None
    PromptServer = None


def _safe_filename(filename):
    name = pathlib.Path(filename or "uploaded_file").name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "uploaded_file"


UPLOAD_CATEGORY_DIRS = {
    "document": "documents",
}


def _upload_dir(category="document"):
    if folder_paths is not None:
        base_dir = pathlib.Path(folder_paths.get_input_directory())
    else:
        base_dir = pathlib.Path(__file__).resolve().parent / "uploads"
    target = base_dir / "universal_file_loader" / UPLOAD_CATEGORY_DIRS.get(category, "documents")
    target.mkdir(parents=True, exist_ok=True)
    return target


if PromptServer is not None:

    @PromptServer.instance.routes.get("/universal_file_loader/config")
    async def upload_config(_request):
        return web.json_response(
            {
                "extension_groups": UPLOAD_EXTENSION_GROUPS,
                "supported_extensions": sorted(SUPPORTED_UPLOAD_EXTENSIONS),
            }
        )

    @PromptServer.instance.routes.post("/universal_file_loader/upload")
    async def upload_document(request):
        post = await request.post()
        upload = post.get("file")
        if upload is None or not getattr(upload, "file", None):
            return web.json_response({"error": "No file was uploaded."}, status=400)

        original_name = _safe_filename(getattr(upload, "filename", "uploaded_file"))
        extension = pathlib.Path(original_name).suffix.lower()
        category = str(post.get("category") or "document")
        if extension not in SUPPORTED_UPLOAD_EXTENSIONS:
            return web.json_response(
                {
                    "error": f"Unsupported file extension: {extension}",
                    "supported_extensions": sorted(SUPPORTED_UPLOAD_EXTENSIONS),
                },
                status=400,
            )

        stem = pathlib.Path(original_name).stem
        timestamp = int(time.time() * 1000)
        target_name = f"{stem}_{timestamp}{extension}"
        target_path = _upload_dir(category) / target_name

        with target_path.open("wb") as handle:
            while True:
                chunk = upload.file.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)

        return web.json_response(
            {
                "name": original_name,
                "saved_name": target_name,
                "path": os.fspath(target_path),
                "size": target_path.stat().st_size,
            }
        )

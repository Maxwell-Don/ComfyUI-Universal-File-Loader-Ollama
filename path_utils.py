import os
import pathlib
import sys

from .constants import PATH_KEYS


PLUGIN_DIR = pathlib.Path(__file__).resolve().parent
VENDOR_DIR = PLUGIN_DIR / "_vendor"


def ensure_vendor_path():
    if VENDOR_DIR.exists():
        vendor_path = str(VENDOR_DIR)
        if vendor_path not in sys.path:
            sys.path.insert(0, vendor_path)


def comfy_base_dirs():
    bases = []
    try:
        import folder_paths

        for attr in ("get_input_directory", "get_temp_directory", "get_output_directory"):
            getter = getattr(folder_paths, attr, None)
            if getter is not None:
                try:
                    bases.append(pathlib.Path(getter()))
                except Exception:
                    pass
    except Exception:
        pass
    return bases


def resolve_existing_path(candidate):
    if candidate is None:
        return None

    try:
        text = os.fspath(candidate).strip()
    except TypeError:
        return None

    if not text:
        return None

    path = pathlib.Path(text)
    if path.exists():
        return os.fspath(path)

    try:
        import folder_paths

        annotated = getattr(folder_paths, "get_annotated_filepath", None)
        if annotated is not None:
            annotated_path = pathlib.Path(annotated(text))
            if annotated_path.exists():
                return os.fspath(annotated_path)
    except Exception:
        pass

    for base in comfy_base_dirs():
        for candidate_path in (base / text, base / pathlib.Path(text).name):
            if candidate_path.exists():
                return os.fspath(candidate_path)

    return None


def extract_path(value):
    if value is None:
        return None
    if isinstance(value, (str, os.PathLike)):
        return resolve_existing_path(value)
    if isinstance(value, dict):
        for key in PATH_KEYS:
            resolved = resolve_existing_path(value.get(key))
            if resolved:
                return resolved
    return None

import json
import urllib.request

from .constants import DEFAULT_MODEL, DEFAULT_OLLAMA_URL


VISION_MODEL_HINTS = (
    "llava",
    "bakllava",
    "moondream",
    "minicpm-v",
    "minicpmv",
    "qwen-vl",
    "qwenvl",
    "qwen2-vl",
    "qwen2.5vl",
    "qwen2.5-vl",
    "qwen3-vl",
    "gemma3",
    "gemma4",
    "vision",
    "vl",
)


def normalize_base_url(base_url):
    base_url = (base_url or DEFAULT_OLLAMA_URL).strip()
    if "://" not in base_url:
        base_url = f"http://{base_url}"
    return base_url.rstrip("/")


def request_json(base_url, path, payload=None, timeout=120):
    url = f"{normalize_base_url(base_url)}{path}"
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8")
    return json.loads(raw) if raw else {}


def ollama_models(base_url=DEFAULT_OLLAMA_URL):
    try:
        data = request_json(base_url, "/api/tags", timeout=3)
    except Exception:
        return [DEFAULT_MODEL]

    names = []
    for item in data.get("models", []):
        name = item.get("name") or item.get("model")
        if name:
            names.append(name)
    return sorted(set(names)) or [DEFAULT_MODEL]


def build_options(
    max_length,
    sampling_mode,
    temperature,
    top_k,
    top_p,
    min_p,
    repeat_penalty,
    seed,
    presence_penalty,
):
    options = {
        "num_predict": int(max_length),
        "temperature": float(temperature),
        "top_k": int(top_k),
        "top_p": float(top_p),
        "min_p": float(min_p),
        "repeat_penalty": float(repeat_penalty),
    }

    if float(presence_penalty) != 0.0:
        options["presence_penalty"] = float(presence_penalty)

    if int(seed) >= 0:
        options["seed"] = int(seed)

    mirostat_map = {
        "default": None,
        "disabled": 0,
        "mirostat": 1,
        "mirostat_v2": 2,
    }
    mirostat = mirostat_map.get(sampling_mode)
    if mirostat is not None:
        options["mirostat"] = mirostat

    return options


def probably_supports_images(model_name):
    normalized = (model_name or "").lower().replace("_", "-")
    return any(hint in normalized for hint in VISION_MODEL_HINTS)


def response_text(data):
    response = data.get("response")
    if not response and data.get("thinking"):
        return (
            "Ollama returned thinking content but no final response. "
            "Set thinking_mode to off or increase max_length, then run again."
        )
    if response is None:
        return json.dumps(data, ensure_ascii=False)
    return response

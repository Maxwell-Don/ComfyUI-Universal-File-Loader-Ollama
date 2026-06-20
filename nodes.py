import urllib.error

from .constants import DEFAULT_OLLAMA_URL
from .environment import diagnose_environment, environment_json, format_environment_report
from .media_inputs import build_ollama_inputs
from .ollama_client import (
    build_options,
    normalize_base_url,
    ollama_models,
    request_json,
    response_text,
)
from .schemas import ANY
from .universal_file_loader import UniversalFileLoader


class OllamaMultiInputPrompt:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "prompt": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "Describe the input or answer the question.",
                    },
                ),
                "model": (ollama_models(),),
                "ollama_url": (
                    "STRING",
                    {
                        "default": DEFAULT_OLLAMA_URL,
                    },
                ),
                "max_length": (
                    "INT",
                    {
                        "default": 2048,
                        "min": 1,
                        "max": 131072,
                        "step": 1,
                    },
                ),
                "sampling_mode": (["default", "disabled", "mirostat", "mirostat_v2"],),
                "temperature": (
                    "FLOAT",
                    {
                        "default": 0.7,
                        "min": 0.0,
                        "max": 5.0,
                        "step": 0.05,
                    },
                ),
                "top_k": (
                    "INT",
                    {
                        "default": 40,
                        "min": 0,
                        "max": 1000,
                        "step": 1,
                    },
                ),
                "top_p": (
                    "FLOAT",
                    {
                        "default": 0.9,
                        "min": 0.0,
                        "max": 1.0,
                        "step": 0.01,
                    },
                ),
                "min_p": (
                    "FLOAT",
                    {
                        "default": 0.0,
                        "min": 0.0,
                        "max": 1.0,
                        "step": 0.01,
                    },
                ),
                "repeat_penalty": (
                    "FLOAT",
                    {
                        "default": 1.1,
                        "min": 0.0,
                        "max": 5.0,
                        "step": 0.05,
                    },
                ),
                "seed": (
                    "INT",
                    {
                        "default": -1,
                        "min": -1,
                        "max": 2147483647,
                        "step": 1,
                    },
                ),
                "presence_penalty": (
                    "FLOAT",
                    {
                        "default": 0.0,
                        "min": -2.0,
                        "max": 2.0,
                        "step": 0.05,
                    },
                ),
                "thinking_mode": (["off", "default", "on"], {"default": "off"}),
                "use_default_template": (
                    "BOOLEAN",
                    {
                        "default": True,
                    },
                ),
            },
            "optional": {
                "text": ("STRING", {"forceInput": True}),
                "image": ("IMAGE",),
                "audio": (ANY, {"forceInput": True}),
                "video": (ANY, {"forceInput": True}),
                "file": (ANY, {"forceInput": True}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("text",)
    FUNCTION = "generate"
    CATEGORY = "Ollama"
    OUTPUT_NODE = True

    def generate(
        self,
        prompt,
        model,
        ollama_url,
        max_length,
        sampling_mode,
        temperature,
        top_k,
        top_p,
        min_p,
        repeat_penalty,
        seed,
        presence_penalty,
        thinking_mode,
        use_default_template,
        text=None,
        image=None,
        audio=None,
        video=None,
        file=None,
    ):
        inputs = build_ollama_inputs(
            prompt=prompt,
            model=model,
            text=text,
            image=image,
            audio=audio,
            video=video,
            file=file,
        )

        payload = {
            "model": model,
            "prompt": inputs["prompt"],
            "stream": False,
            "options": build_options(
                max_length=max_length,
                sampling_mode=sampling_mode,
                temperature=temperature,
                top_k=top_k,
                top_p=top_p,
                min_p=min_p,
                repeat_penalty=repeat_penalty,
                seed=seed,
                presence_penalty=presence_penalty,
            ),
            "think": thinking_mode == "on",
        }

        if inputs["images"]:
            payload["images"] = inputs["images"]

        if not use_default_template:
            payload["raw"] = True

        try:
            data = request_json(ollama_url, "/api/generate", payload=payload, timeout=600)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            if error.code == 400 and "context" in detail.lower():
                raise RuntimeError(
                    "Ollama context is too small for this request. "
                    "Use a model with a larger context, reduce connected images/video frames, "
                    "or shorten the prompt/file text. Original error: "
                    f"{detail}"
                ) from error
            raise RuntimeError(f"Ollama HTTP {error.code}: {detail}") from error
        except urllib.error.URLError as error:
            raise RuntimeError(
                f"Cannot connect to Ollama at {normalize_base_url(ollama_url)}. "
                "Start Ollama or change ollama_url."
            ) from error

        response = response_text(data)
        if inputs["warnings"]:
            response += "\n\n[Input warnings]\n" + "\n".join(f"- {warning}" for warning in inputs["warnings"])
        return {"ui": {"text": [response]}, "result": (response,)}


class UniversalFileLoaderEnvironment:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "ollama_url": (
                    "STRING",
                    {
                        "default": DEFAULT_OLLAMA_URL,
                    },
                ),
            }
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("report", "diagnostics_json")
    FUNCTION = "run"
    CATEGORY = "loaders/document"
    OUTPUT_NODE = True

    def run(self, ollama_url):
        report = diagnose_environment(ollama_url)
        text = format_environment_report(report)
        diagnostics_json = environment_json(report)
        return {"ui": {"text": [text]}, "result": (text, diagnostics_json)}


NODE_CLASS_MAPPINGS = {
    "OllamaMultiInputPrompt": OllamaMultiInputPrompt,
    "UniversalFileLoader": UniversalFileLoader,
    "UniversalFileLoaderEnvironment": UniversalFileLoaderEnvironment,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "OllamaMultiInputPrompt": "Ollama Multi Input Prompt",
    "UniversalFileLoader": "Universal File Loader",
    "UniversalFileLoaderEnvironment": "Universal File Loader Environment",
}

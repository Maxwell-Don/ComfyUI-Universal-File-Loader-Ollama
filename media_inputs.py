import base64
import io
import json
import mimetypes
import os
import pathlib
import wave

import numpy as np
from PIL import Image

from .constants import IMAGE_EXTENSIONS, TRANSCRIPT_EXTENSIONS, VIDEO_EXTENSIONS
from .ollama_client import probably_supports_images
from .path_utils import extract_path


VIDEO_FRAME_CACHE = {}
VIDEO_FRAME_CACHE_LIMIT = 16
MAX_OLLAMA_IMAGE_EDGE = 768


def _video_cache_key(path, max_frames):
    try:
        stat = pathlib.Path(path).stat()
        return (os.fspath(path), stat.st_mtime_ns, stat.st_size, int(max_frames))
    except OSError:
        return None


def _cache_get(key):
    if key is None:
        return None
    return VIDEO_FRAME_CACHE.get(key)


def _cache_put(key, value):
    if key is None:
        return value
    if len(VIDEO_FRAME_CACHE) >= VIDEO_FRAME_CACHE_LIMIT:
        first_key = next(iter(VIDEO_FRAME_CACHE))
        VIDEO_FRAME_CACHE.pop(first_key, None)
    VIDEO_FRAME_CACHE[key] = value
    return value


def pil_image_to_png_b64(image):
    image = image.convert("RGB")
    if max(image.size) > MAX_OLLAMA_IMAGE_EDGE:
        image.thumbnail((MAX_OLLAMA_IMAGE_EDGE, MAX_OLLAMA_IMAGE_EDGE), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def image_tensor_to_png_b64(image_tensor, max_images=8):
    if image_tensor is None:
        return []

    try:
        array = image_tensor.detach().cpu().numpy()
    except AttributeError:
        array = np.asarray(image_tensor)

    if array.ndim not in (3, 4):
        return []
    if not np.issubdtype(array.dtype, np.number):
        return []

    if array.ndim == 3:
        array = array[None, ...]

    encoded_images = []
    for frame in array[:max_images]:
        if np.issubdtype(frame.dtype, np.floating) and frame.max(initial=0) <= 1.0:
            frame = frame * 255.0
        frame = np.clip(frame, 0, 255).astype(np.uint8)
        if frame.shape[-1] == 1:
            frame = np.repeat(frame, 3, axis=-1)
        image = Image.fromarray(frame[:, :, :3], "RGB")
        encoded_images.append(pil_image_to_png_b64(image))

    return encoded_images


def read_text_file(path, max_chars=200000):
    mime, _ = mimetypes.guess_type(path)
    if mime and not (mime.startswith("text/") or mime in {"application/json", "application/xml"}):
        return None

    try:
        raw = pathlib.Path(path).read_bytes()
    except OSError:
        return None

    for encoding in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        return None

    if len(text) > max_chars:
        return text[:max_chars] + "\n\n[File content truncated.]"
    return text


def image_path_to_png_b64(path):
    with Image.open(path) as image:
        return pil_image_to_png_b64(image)


def collect_image_inputs(value, max_images=8):
    images = image_tensor_to_png_b64(value, max_images=max_images)
    if images:
        return images, []

    if isinstance(value, dict):
        for key in ("images", "image", "frames", "frame", "samples"):
            nested_images = image_tensor_to_png_b64(value.get(key), max_images=max_images)
            if nested_images:
                return nested_images, []

    path = extract_path(value)
    if not path:
        return [], []

    extension = pathlib.Path(path).suffix.lower()
    if extension not in IMAGE_EXTENSIONS:
        return [], [f"Image input path is not a supported image file: {path}"]

    try:
        return [image_path_to_png_b64(path)], []
    except Exception as error:
        return [], [f"Failed to read image input '{path}': {error}"]


def collect_video_frames_with_pyav(path, max_frames=8):
    try:
        import av
    except ImportError:
        return [], [
            "Video file analysis needs OpenCV or PyAV. Install opencv-python-headless or av into this plugin's _vendor directory."
        ]

    try:
        container = av.open(path)
    except Exception as error:
        return [], [f"PyAV could not open video file '{path}': {error}"]

    try:
        stream = next((item for item in container.streams if item.type == "video"), None)
        if stream is None:
            return [], [f"PyAV found no video stream in file: {path}"]

        frame_count = int(stream.frames or 0)
        fps = float(stream.average_rate) if stream.average_rate else 0.0
        duration = float(container.duration / 1_000_000) if container.duration else None
        max_frames = max(1, int(max_frames))
        step = max(1, frame_count // max_frames) if frame_count else 1
        min_time_gap = (duration / max_frames) if duration else 2.0
        last_time = None
        images = []

        for index, frame in enumerate(container.decode(stream)):
            if frame_count:
                should_keep = index % step == 0
            else:
                frame_time = frame.time
                should_keep = frame_time is None or last_time is None or frame_time - last_time >= min_time_gap
                if should_keep and frame_time is not None:
                    last_time = frame_time

            if should_keep:
                images.append(pil_image_to_png_b64(frame.to_image()))
                if len(images) >= max_frames:
                    break

        summary = f"Video file: {path}; extracted_frames: {len(images)}"
        if frame_count:
            summary += f"; total_frames: {frame_count}"
        if fps:
            summary += f"; fps: {fps:.2f}"
        if duration:
            summary += f"; duration_seconds: {duration:.2f}"
        if stream.width and stream.height:
            summary += f"; resolution: {stream.width}x{stream.height}"

        if not images:
            return [], [summary + "; no frames could be extracted."]
        return images, [summary]
    finally:
        container.close()


def collect_video_frames(value, max_frames=8):
    tensor_frames = image_tensor_to_png_b64(value, max_images=max_frames)
    if tensor_frames:
        return tensor_frames, [f"Video input supplied {len(tensor_frames)} frame tensor(s)."]

    if isinstance(value, dict):
        for key in ("frames", "images", "image", "samples"):
            nested_frames = image_tensor_to_png_b64(value.get(key), max_images=max_frames)
            if nested_frames:
                return nested_frames, [f"Video input supplied {len(nested_frames)} frame tensor(s)."]

    path = extract_path(value)
    if not path:
        return [], []

    extension = pathlib.Path(path).suffix.lower()
    if extension in IMAGE_EXTENSIONS:
        try:
            return [image_path_to_png_b64(path)], [f"Video input was a still image: {path}"]
        except Exception as error:
            return [], [f"Failed to read still image video input '{path}': {error}"]

    if extension not in VIDEO_EXTENSIONS:
        return [], [f"Video input path is not a supported video file: {path}"]

    cache_key = _video_cache_key(path, max_frames)
    cached = _cache_get(cache_key)
    if cached is not None:
        images, notes = cached
        return list(images), list(notes) + ["Video frames loaded from in-memory cache."]

    try:
        import cv2
    except ImportError:
        result = collect_video_frames_with_pyav(path, max_frames=max_frames)
        if result[0]:
            _cache_put(cache_key, (list(result[0]), list(result[1])))
        return result

    capture = cv2.VideoCapture(path)
    if not capture.isOpened():
        return [], [f"OpenCV could not open video file: {path}"]

    try:
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        max_frames = max(1, int(max_frames))
        images = []

        if frame_count > 0:
            indices = np.linspace(0, max(frame_count - 1, 0), num=min(max_frames, frame_count), dtype=int)
            for index in indices:
                capture.set(cv2.CAP_PROP_POS_FRAMES, int(index))
                ok, frame = capture.read()
                if not ok:
                    continue
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                images.append(pil_image_to_png_b64(Image.fromarray(rgb)))
        else:
            step = max(1, int((fps or 24) * 2))
            index = 0
            while len(images) < max_frames:
                ok, frame = capture.read()
                if not ok:
                    break
                if index % step == 0:
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    images.append(pil_image_to_png_b64(Image.fromarray(rgb)))
                index += 1

        duration = frame_count / fps if frame_count and fps else None
        summary = f"Video file: {path}; extracted_frames: {len(images)}"
        if frame_count:
            summary += f"; total_frames: {frame_count}"
        if fps:
            summary += f"; fps: {fps:.2f}"
        if duration:
            summary += f"; duration_seconds: {duration:.2f}"
        if width and height:
            summary += f"; resolution: {width}x{height}"

        if not images:
            return [], [summary + "; no frames could be extracted."]
        result = (images, [summary])
        _cache_put(cache_key, (list(result[0]), list(result[1])))
        return result
    finally:
        capture.release()


def read_transcript_sidecar(path, max_chars=200000):
    base = pathlib.Path(path)
    for extension in TRANSCRIPT_EXTENSIONS:
        transcript_path = base.with_suffix(extension)
        if transcript_path.exists():
            text = read_text_file(transcript_path, max_chars=max_chars)
            if text:
                return text, os.fspath(transcript_path)
    return None, None


def audio_metadata(path):
    metadata = []
    try:
        stat = pathlib.Path(path).stat()
        metadata.append(f"bytes: {stat.st_size}")
    except OSError:
        pass

    if pathlib.Path(path).suffix.lower() == ".wav":
        try:
            with wave.open(path, "rb") as handle:
                frames = handle.getnframes()
                rate = handle.getframerate()
                channels = handle.getnchannels()
                duration = frames / rate if rate else 0
            metadata.append(
                f"wav_channels: {channels}; sample_rate: {rate}; duration_seconds: {duration:.2f}"
            )
        except Exception:
            pass

    return "; ".join(metadata)


def transcribe_audio_if_available(path):
    model_name = os.environ.get("OLLAMA_MULTIINPUT_WHISPER_MODEL")
    if not model_name:
        return None, (
            "Audio transcription is not configured. Set OLLAMA_MULTIINPUT_WHISPER_MODEL "
            "and install faster-whisper or openai-whisper to enable speech-to-text."
        )

    try:
        from faster_whisper import WhisperModel

        model = WhisperModel(model_name, device=os.environ.get("OLLAMA_MULTIINPUT_WHISPER_DEVICE", "cpu"))
        segments, _ = model.transcribe(path)
        text = "\n".join(segment.text.strip() for segment in segments if segment.text.strip())
        return text, None
    except ImportError:
        pass
    except Exception as error:
        return None, f"faster-whisper transcription failed: {error}"

    try:
        import whisper

        model = whisper.load_model(model_name)
        result = model.transcribe(path, fp16=False)
        return (result.get("text") or "").strip(), None
    except ImportError:
        return None, "Install faster-whisper or openai-whisper to enable audio transcription."
    except Exception as error:
        return None, f"openai-whisper transcription failed: {error}"


def summarize_attachment(label, value):
    if value is None:
        return None

    if isinstance(value, dict):
        if value.get("type") == "universal_file_loader_result" or (
            "text" in value and "metadata" in value
        ):
            metadata = value.get("metadata") or {}
            source = metadata.get("file_name") or value.get("path") or "uploaded document"
            status = metadata.get("status")
            text = value.get("text") or ""
            warnings = value.get("warnings") or []
            header = f"[{label}: {source}]"
            if status:
                header += f"\nstatus: {status}"
            if warnings:
                header += "\nwarnings: " + "; ".join(str(item) for item in warnings[:5])
            return f"{header}\n{text}"

    path = extract_path(value)
    if path:
        text = read_text_file(path)
        if text is not None:
            return f"[{label} file: {path}]\n{text}"
        return f"[{label} file attached: {path}. Binary media is not sent directly by this node.]"

    if isinstance(value, bytes):
        return f"[{label} bytes attached: {len(value)} bytes. Binary media is not sent directly by this node.]"

    if isinstance(value, dict):
        preview = {}
        for key, item in value.items():
            if isinstance(item, (str, int, float, bool)) or item is None:
                preview[key] = item
            else:
                preview[key] = type(item).__name__
        return f"[{label} metadata]\n{json.dumps(preview, ensure_ascii=False, indent=2)}"

    return f"[{label} input]\n{str(value)[:4000]}"


def summarize_audio_source(value, transcription_mode="auto"):
    if value is None:
        return None

    if isinstance(value, dict):
        if "waveform" in value or "sample_rate" in value:
            details = []
            sample_rate = value.get("sample_rate")
            if sample_rate:
                details.append(f"sample_rate: {sample_rate}")
            waveform = value.get("waveform")
            shape = getattr(waveform, "shape", None)
            if shape is not None:
                details.append(f"waveform_shape: {tuple(shape)}")
            return (
                "[Audio input]\n"
                + ("; ".join(details) + "\n" if details else "")
                + "Ollama /api/generate does not accept raw audio bytes directly. "
                "Connect an audio transcription node to the text input for speech/content analysis."
            )
        for key in ("transcript", "text", "caption", "captions"):
            transcript = value.get(key)
            if isinstance(transcript, str) and transcript.strip():
                return f"[Audio transcript]\n{transcript.strip()}"

    path = extract_path(value)
    if path:
        transcript, transcript_path = read_transcript_sidecar(path)
        if transcript:
            return f"[Audio transcript: {transcript_path}]\n{transcript}"

        details = audio_metadata(path)
        parts = [f"[Audio file: {path}]"]
        if details:
            parts.append(details)
        if transcription_mode != "off":
            transcript, warning = transcribe_audio_if_available(path)
            if transcript:
                parts.append("[Transcription]\n" + transcript)
            elif warning:
                parts.append("warning: " + warning)
        parts.append(
            "Ollama /api/generate does not accept raw audio bytes directly; "
            "this node sends transcripts or audio metadata as text context."
        )
        return "\n".join(parts)

    return summarize_attachment("Audio", value)


def summarize_video_source(value, extracted_frame_count):
    if value is None:
        return None, []

    frames, notes = collect_video_frames(value, max_frames=extracted_frame_count)
    if frames:
        return "[Video visual input]\n" + "\n".join(notes), frames

    summary = summarize_attachment("Video", value)
    if notes:
        note_text = "\n".join("warning: " + note for note in notes)
        return "\n".join(part for part in (summary, note_text) if part), []
    return summary, []


def build_ollama_inputs(
    prompt,
    model,
    text=None,
    image=None,
    audio=None,
    video=None,
    file=None,
    video_frame_count=8,
    audio_transcription="auto",
):
    prompt_parts = [prompt.strip()]
    warnings = []
    if text:
        prompt_parts.append(f"[Text input]\n{text}")

    summary = summarize_audio_source(audio, audio_transcription)
    if summary:
        prompt_parts.append(summary)

    video_images = []
    summary, frames = summarize_video_source(video, video_frame_count)
    if summary:
        prompt_parts.append(summary)
    video_images.extend(frames)

    summary = summarize_attachment("File", file)
    if summary:
        prompt_parts.append(summary)

    images, image_warnings = collect_image_inputs(image)
    warnings.extend(image_warnings)
    images.extend(video_images)

    if images and not probably_supports_images(model):
        warnings.append(
            f"Model '{model}' may not support image inputs. Use a vision-capable Ollama model for image/video analysis."
        )

    for warning in warnings:
        prompt_parts.append(f"[Input warning]\n{warning}")

    return {
        "prompt": "\n\n".join(part for part in prompt_parts if part),
        "images": images,
        "warnings": warnings,
    }

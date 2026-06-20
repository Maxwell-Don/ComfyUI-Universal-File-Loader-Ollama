# ComfyUI Universal File Loader + Ollama

[English](#english) | [中文](#中文)

## English

A local-first private file creation workflow plugin for ComfyUI. The core node, `Universal File Loader`, uploads and parses many document/file formats, then passes extracted text, tables, and metadata to `Ollama Multi Input Prompt` for summarization, analysis, rewriting, prompt creation, and knowledge extraction with local or private-network Ollama models.

The main idea: parse files locally, call models locally, and keep private user files on the user's own machine whenever possible.

### Features

- Upload and parse many file formats into unified text, structured JSON, and metadata.
- Call local Ollama models with model discovery and common generation parameters.
- Includes ready-to-import workflows for documents, images, audio transcription, and video frame plus audio transcript analysis.
- Handles optional dependency failures gracefully, without breaking ComfyUI plugin loading.
- Parser registry design for future format extensions.

### Nodes

```text
loaders/document / Universal File Loader
Ollama / Ollama Multi Input Prompt
loaders/document / Universal File Loader Environment
```

### Privacy

- `Universal File Loader` stores uploaded files under the local ComfyUI input directory, for example `ComfyUI/input/universal_file_loader/documents`.
- File parsing runs in the local Python environment.
- `Ollama Multi Input Prompt` defaults to `http://127.0.0.1:11434`, the local Ollama service.
- This plugin does not call cloud model APIs by default. Content may leave the machine only if you change `ollama_url` to a remote endpoint or connect other cloud nodes yourself.

See [PRIVACY.md](PRIVACY.md) for details.

### Supported File Formats

| Category | Extensions | Notes |
| --- | --- | --- |
| Text and Markdown | `.txt`, `.md` | Direct text reading; Markdown headings are extracted |
| Delimited tables | `.csv`, `.tsv` | Parsed into text and table JSON |
| Structured text | `.json`, `.xml`, `.yaml`, `.yml` | JSON/YAML are rendered as structured text; XML element text is extracted |
| Web pages | `.html`, `.htm` | Extracts readable body text and title |
| PDF | `.pdf` | Embedded text first; scanned PDF OCR is optional |
| Modern Office | `.docx`, `.xlsx`, `.xlsm`, `.pptx` | Parses paragraphs, tables, sheets, and slides |
| OpenDocument | `.odt`, `.ods`, `.odp` | Parsed through OpenDocument libraries |
| Rich text and ebooks | `.rtf`, `.epub` | Extracts body text |
| Subtitles | `.srt`, `.vtt` | Extracts subtitle text and cue structure |
| Legacy Office / WPS | `.doc`, `.xls`, `.ppt`, `.wps`, `.et`, `.dps` | Requires LibreOffice headless conversion |
| Binary Excel | `.xlsb` | Reads sheets through `pyxlsb` |
| Email | `.eml`, `.msg` | Extracts body and attachment metadata |
| Image OCR | `.png`, `.jpg`, `.jpeg`, `.webp`, `.tiff`, `.tif` | Requires Tesseract OCR |

Note: image OCR treats images as text documents. For visual understanding, use ComfyUI's built-in `Load Image` node and connect it to `Ollama Multi Input Prompt.image` with a vision-capable Ollama model.

### Installation

Clone this repository into ComfyUI's `custom_nodes` directory:

```powershell
cd ComfyUI\custom_nodes
git clone https://github.com/<your-name>/ComfyUI-Universal-File-Loader-Ollama.git
cd ComfyUI-Universal-File-Loader-Ollama
```

Install base dependencies:

```powershell
..\..\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Install document parsing dependencies:

```powershell
..\..\.venv\Scripts\python.exe -m pip install -r requirements-documents.txt
```

Or run:

```powershell
..\..\.venv\Scripts\python.exe install.py
```

Restart ComfyUI after installation.

### Optional External Tools

| Tool | Purpose |
| --- | --- |
| Ollama | Local model inference, required for the Ollama node |
| LibreOffice | Legacy Office and WPS conversion |
| Tesseract OCR | Image OCR and scanned PDF OCR |
| FFmpeg | Commonly used by audio/video workflows, Whisper, and VideoHelperSuite |

Ollama example:

```powershell
ollama serve
ollama pull qwen3.5:9b
```

Image/video analysis requires a vision-capable model such as LLaVA, Qwen-VL, or Gemma vision models.

### Example Workflows

Ready-to-import workflows:

```text
examples/01_document_to_ollama.json
examples/02_image_to_ollama.json
examples/03_audio_to_ollama_with_whisper.json
examples/04_video_to_ollama_with_vhs_whisper.json
```

After importing, select real input files and change the model in `Ollama Multi Input Prompt` to one that is already downloaded in your local Ollama.

#### Document Analysis

```text
Universal File Loader.file -> Ollama Multi Input Prompt.file
```

Works for PDF, Word, Excel, PowerPoint, Markdown, TXT, CSV, JSON, HTML, RTF, ODT, EPUB, subtitles, email, and other supported documents.

#### Image Analysis

```text
Load Image.IMAGE -> Ollama Multi Input Prompt.image
```

Requires a vision model. Text-only models cannot truly understand images.

#### Audio Analysis

Recommended with `ComfyUI-VideoHelperSuite` and `ComfyUI-Whisper`:

```text
VHS_LoadAudioUpload.audio -> Apply Whisper.audio
Apply Whisper.text -> Ollama Multi Input Prompt.text
```

Ollama `/api/generate` does not directly understand raw audio, so speech should be transcribed first.

#### Video Analysis

```text
VHS_LoadVideo.IMAGE -> Ollama Multi Input Prompt.image
VHS_LoadVideo.audio -> Apply Whisper.audio
Apply Whisper.text -> Ollama Multi Input Prompt.text
```

Video frames go through the vision input, while audio is transcribed by Whisper and passed as text.

### Universal File Loader Outputs

- `file`: recommended object for `Ollama Multi Input Prompt.file`; includes path, text, metadata, and warnings.
- `text`: extracted plain text.
- `structured_json`: unified result with `text`, `metadata`, `sections`, `tables`, and `warnings`.
- `metadata_json`: file name, extension, size, page/sheet/slide counts, status, and parser metadata.

Unified result shape:

```json
{
  "text": "...",
  "metadata": {
    "file_name": "example.pdf",
    "extension": ".pdf",
    "status": "ok"
  },
  "sections": [],
  "tables": [],
  "warnings": []
}
```

### FAQ

**No output?**

Run `Universal File Loader Environment` first to check Ollama, Python dependencies, LibreOffice, Tesseract, and FFmpeg.

**Context size error?**

Reduce `max_text_chars`, shorten the prompt, reduce video frames, or use an Ollama model with a larger context window.

**Why does audio not work directly?**

Ollama `/api/generate` does not accept raw audio semantics. Transcribe audio with Whisper, then send the transcript to the Ollama node.

**Why are image or video frames not understood?**

Make sure the selected Ollama model supports image inputs.

### Development

Run:

```powershell
python -m compileall -q .
```

For public releases, do not commit `_vendor`, caches, test input files, model files, or local ComfyUI output files. Install dependencies through `requirements.txt` and `requirements-documents.txt`.

## 中文

一个面向 ComfyUI 的本地私密文件创作工作流插件。核心节点 `Universal File Loader` 可以上传并解析多种文档/文件格式，再把解析后的文本、表格和元信息交给 `Ollama Multi Input Prompt`，调用本机或私有网络中的 Ollama 模型进行总结、分析、改写、提示词创作和知识提取。

核心理念：文件在本地解析，模型在本地调用，尽量让用户的私密文件不离开自己的设备。

### 核心功能

- 多格式文件上传和解析，统一输出文本、结构化 JSON 和元信息。
- 直接接入本地 Ollama，支持已下载模型列表和常用采样参数。
- 支持文档、图片、音频转写、视频抽帧加音轨转写等示例工作流。
- 缺少可选依赖时返回清晰状态，不让整个 ComfyUI 插件加载失败。
- 解析器注册机制可扩展，后续可以继续增加新格式。

### 节点

```text
loaders/document / Universal File Loader
Ollama / Ollama Multi Input Prompt
loaders/document / Universal File Loader Environment
```

### 隐私说明

- `Universal File Loader` 会把上传文件保存到 ComfyUI 的本地 input 目录下，例如 `ComfyUI/input/universal_file_loader/documents`。
- 文件解析在本机 Python 环境内完成。
- `Ollama Multi Input Prompt` 默认请求 `http://127.0.0.1:11434`，也就是本机 Ollama 服务。
- 本插件不会主动调用云端模型 API。只有当你把 `ollama_url` 改成远程地址，或连接其他云端节点时，内容才可能离开本机。

更多细节见 [PRIVACY.md](PRIVACY.md)。

### 支持的文件格式

| 类别 | 扩展名 | 说明 |
| --- | --- | --- |
| 文本与 Markdown | `.txt`, `.md` | 直接读取文本，Markdown 会提取标题结构 |
| 表格文本 | `.csv`, `.tsv` | 解析为文本和表格 JSON |
| 结构化文本 | `.json`, `.xml`, `.yaml`, `.yml` | JSON/YAML 会格式化为结构化文本，XML 会提取元素文本 |
| 网页 | `.html`, `.htm` | 提取可读正文和标题 |
| PDF | `.pdf` | 优先提取内嵌文本；扫描 PDF 可选 OCR |
| 现代 Office | `.docx`, `.xlsx`, `.xlsm`, `.pptx` | 直接解析正文、表格、sheet、slide |
| 开放文档 | `.odt`, `.ods`, `.odp` | 使用 OpenDocument 解析 |
| 富文本与电子书 | `.rtf`, `.epub` | 提取正文文本 |
| 字幕 | `.srt`, `.vtt` | 提取字幕文本和 cue 结构 |
| 旧 Office / WPS | `.doc`, `.xls`, `.ppt`, `.wps`, `.et`, `.dps` | 需要 LibreOffice headless 转换 |
| 二进制 Excel | `.xlsb` | 使用 `pyxlsb` 读取 sheet |
| 邮件 | `.eml`, `.msg` | 提取正文和附件元信息 |
| 图片 OCR | `.png`, `.jpg`, `.jpeg`, `.webp`, `.tiff`, `.tif` | 需要 Tesseract OCR |

注意：图片 OCR 是“把图片当文档识别文字”。如果你想做视觉理解，请使用 ComfyUI 自带 `Load Image` 接到 `Ollama Multi Input Prompt.image`，并选择支持视觉的 Ollama 模型。

### 安装

在 ComfyUI 的 `custom_nodes` 目录中克隆仓库：

```powershell
cd ComfyUI\custom_nodes
git clone https://github.com/<your-name>/ComfyUI-Universal-File-Loader-Ollama.git
cd ComfyUI-Universal-File-Loader-Ollama
```

安装基础依赖：

```powershell
..\..\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

安装文档解析依赖：

```powershell
..\..\.venv\Scripts\python.exe -m pip install -r requirements-documents.txt
```

也可以运行安装脚本：

```powershell
..\..\.venv\Scripts\python.exe install.py
```

然后重启 ComfyUI。

### 可选外部工具

| 工具 | 用途 |
| --- | --- |
| Ollama | 本地模型调用，必须安装并启动 |
| LibreOffice | 解析 `.doc`, `.ppt`, `.wps`, `.et`, `.dps` 等旧格式 |
| Tesseract OCR | 图片 OCR 和扫描 PDF OCR |
| FFmpeg | 音视频工作流、Whisper 和 VideoHelperSuite 常用 |

Ollama 示例：

```powershell
ollama serve
ollama pull qwen3.5:9b
```

图片/视频分析需要视觉模型，例如 LLaVA、Qwen-VL、Gemma 视觉模型等。

### 示例工作流

仓库提供 4 个可导入 ComfyUI 的示例：

```text
examples/01_document_to_ollama.json
examples/02_image_to_ollama.json
examples/03_audio_to_ollama_with_whisper.json
examples/04_video_to_ollama_with_vhs_whisper.json
```

导入后需要选择真实文件，并把 `Ollama Multi Input Prompt` 里的模型改成本机已下载模型。

#### 文档分析

```text
Universal File Loader.file -> Ollama Multi Input Prompt.file
```

适合分析 PDF、Word、Excel、PPT、Markdown、TXT、CSV、JSON、HTML、RTF、ODT、EPUB、字幕、邮件等文件。

#### 图片分析

```text
Load Image.IMAGE -> Ollama Multi Input Prompt.image
```

需要视觉模型。纯文本模型不能真正理解图片。

#### 音频分析

推荐安装 `ComfyUI-VideoHelperSuite` 和 `ComfyUI-Whisper`：

```text
VHS_LoadAudioUpload.audio -> Apply Whisper.audio
Apply Whisper.text -> Ollama Multi Input Prompt.text
```

Ollama `/api/generate` 不直接理解原始音频，所以要先转写成文本。

#### 视频分析

```text
VHS_LoadVideo.IMAGE -> Ollama Multi Input Prompt.image
VHS_LoadVideo.audio -> Apply Whisper.audio
Apply Whisper.text -> Ollama Multi Input Prompt.text
```

视频画面走视觉输入，音轨走 Whisper 转写文本，再交给 Ollama 综合分析。

### Universal File Loader 输出

- `file`：推荐连接到 `Ollama Multi Input Prompt.file` 的对象，包含路径、文本、元信息和警告。
- `text`：解析出的纯文本。
- `structured_json`：统一结构化结果，包含 `text`、`metadata`、`sections`、`tables`、`warnings`。
- `metadata_json`：文件名、扩展名、大小、页数、sheet 数、slide 数、解析状态等元信息。

统一结果结构：

```json
{
  "text": "...",
  "metadata": {
    "file_name": "example.pdf",
    "extension": ".pdf",
    "status": "ok"
  },
  "sections": [],
  "tables": [],
  "warnings": []
}
```

### 常见问题

**没有输出怎么办？**

先运行 `Universal File Loader Environment`，检查 Ollama、Python 依赖、LibreOffice、Tesseract 和 FFmpeg。

**遇到 context size 错误怎么办？**

减少 `max_text_chars`，缩短 prompt，减少视频帧数量，或者换更大上下文的 Ollama 模型。

**为什么音频没有被模型理解？**

Ollama 的 `/api/generate` 不接收原始音频语义。请先用 Whisper 转写，再把文本接入 Ollama 节点。

**为什么图片/视频帧没有被理解？**

请确认使用的是支持视觉输入的 Ollama 模型。

### 开发与发布

运行基础检查：

```powershell
python -m compileall -q .
```

发布仓库建议不要提交 `_vendor`、缓存、测试输入文件、模型文件和本地输出文件。依赖请通过 `requirements.txt` 和 `requirements-documents.txt` 安装。

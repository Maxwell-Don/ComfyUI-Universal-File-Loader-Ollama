# Privacy / 隐私说明

## English

This project is designed for local-first private file processing:

- Uploaded files are stored under the local ComfyUI input directory.
- File parsing runs in the local Python environment.
- The default Ollama endpoint is `http://127.0.0.1:11434`, the local Ollama service.
- The plugin does not call cloud model APIs by default.

Important notes:

- If you change `ollama_url` to a remote server, prompts, parsed text, and images are sent to that server.
- If you connect other cloud nodes, data may be uploaded by those nodes.
- Example audio/video workflows use third-party ComfyUI nodes; review their privacy behavior separately.
- Uploaded files remain in the local ComfyUI input directory until you remove them.

## 中文

本项目主打本地私密文件处理：

- 上传文件保存到本机 ComfyUI input 目录。
- 文件解析在本机 Python 环境内完成。
- Ollama 默认地址是 `http://127.0.0.1:11434`，也就是本机模型服务。
- 插件不会主动调用云端模型 API。

需要注意：

- 如果你把 `ollama_url` 改成远程服务器，prompt、解析文本和图片会发送到该服务器。
- 如果你连接其他云端节点，数据可能被对应节点上传。
- 示例音视频工作流依赖第三方 ComfyUI 节点，具体隐私行为请查看对应项目。
- 上传文件会留在本机 ComfyUI input 目录中，需要时请自行清理。

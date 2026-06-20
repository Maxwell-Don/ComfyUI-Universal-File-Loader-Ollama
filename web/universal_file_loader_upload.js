import { app } from "../../../scripts/app.js";

const DOCUMENT_ACCEPT_EXTENSIONS = [
  ".txt",
  ".md",
  ".csv",
  ".tsv",
  ".json",
  ".html",
  ".htm",
  ".pdf",
  ".docx",
  ".xlsx",
  ".pptx",
  ".rtf",
  ".xml",
  ".yaml",
  ".yml",
  ".odt",
  ".ods",
  ".odp",
  ".xlsm",
  ".epub",
  ".srt",
  ".vtt",
  ".doc",
  ".xls",
  ".ppt",
  ".wps",
  ".et",
  ".dps",
  ".xlsb",
  ".eml",
  ".msg",
  ".png",
  ".jpg",
  ".jpeg",
  ".webp",
  ".tiff",
  ".tif",
].join(",");

const FALLBACK_ACCEPT = {
  document: DOCUMENT_ACCEPT_EXTENSIONS,
};

let uploadConfigPromise = null;

function getUploadConfig() {
  if (!uploadConfigPromise) {
    uploadConfigPromise = fetch("/universal_file_loader/config")
      .then((response) => {
        if (!response.ok) {
          throw new Error(`Config failed: ${response.status}`);
        }
        return response.json();
      })
      .catch((error) => {
        console.warn("[UniversalFileLoader] Falling back to built-in upload config", error);
        return null;
      });
  }
  return uploadConfigPromise;
}

function acceptForGroup(config, group) {
  const extensions = config?.extension_groups?.[group];
  if (Array.isArray(extensions) && extensions.length) {
    return extensions.join(",");
  }
  return FALLBACK_ACCEPT[group] || "";
}

function findWidget(node, name) {
  return node.widgets?.find((widget) => widget.name === name);
}

function setWidgetValue(node, name, value) {
  const widget = findWidget(node, name);
  if (!widget) {
    return;
  }
  widget.value = value;
  widget.callback?.(value);
  node.graph?.setDirtyCanvas(true, true);
}

function hidePathWidget(node, name) {
  const widget = findWidget(node, name);
  if (!widget) {
    return;
  }
  widget.hidden = true;
  widget.computeSize = () => [0, -4];
}

function createUploadWidget(node, options) {
  const {
    acceptGroup,
    label,
    targetWidget,
    clearWidget = null,
    initialStatus = "Choose a local file to upload.",
  } = options;
  const container = document.createElement("div");
  container.style.display = "flex";
  container.style.flexDirection = "column";
  container.style.gap = "6px";
  container.style.padding = "4px 0";

  const row = document.createElement("div");
  row.style.display = "flex";
  row.style.gap = "6px";
  row.style.alignItems = "center";

  const title = document.createElement("div");
  title.textContent = label;
  title.style.fontSize = "12px";
  title.style.fontWeight = "600";
  title.style.opacity = "0.9";

  const input = document.createElement("input");
  input.type = "file";
  input.accept = FALLBACK_ACCEPT[acceptGroup] || "";
  input.style.maxWidth = "100%";

  getUploadConfig().then((config) => {
    input.accept = acceptForGroup(config, acceptGroup);
  });

  const status = document.createElement("div");
  status.textContent = initialStatus;
  status.style.fontSize = "11px";
  status.style.opacity = "0.8";
  status.style.wordBreak = "break-all";

  row.appendChild(input);
  container.appendChild(title);
  container.appendChild(row);
  container.appendChild(status);

  input.addEventListener("change", async () => {
    const file = input.files?.[0];
    if (!file) {
      return;
    }

    status.textContent = `Uploading ${file.name} ...`;
    const form = new FormData();
    form.append("file", file, file.name);
    form.append("category", acceptGroup);

    try {
      const response = await fetch("/universal_file_loader/upload", {
        method: "POST",
        body: form,
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || `Upload failed: ${response.status}`);
      }

      setWidgetValue(node, targetWidget, data.path);
      if (clearWidget) {
        setWidgetValue(node, clearWidget, "");
      }
      status.textContent = `Uploaded: ${data.name}`;
    } catch (error) {
      status.textContent = error.message;
      console.error("[UniversalFileLoader] Upload failed", error);
    }
  });

  return container;
}

app.registerExtension({
  name: "Comfy.UniversalFileLoader.Upload",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== "UniversalFileLoader") {
      return;
    }

    const originalOnNodeCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      originalOnNodeCreated?.apply(this, arguments);

      if (this.__universalFileUploadWidget) {
        return;
      }
      this.__universalFileUploadWidget = true;

      hidePathWidget(this, "uploaded_file");
      const uploadWidget = createUploadWidget(this, {
        acceptGroup: "document",
        label: "Document upload",
        targetWidget: "uploaded_file",
        clearWidget: "advanced_file_path",
        initialStatus: "Choose a local document to upload.",
      });
      const node = this;
      this.addDOMWidget("upload_document", "div", uploadWidget, {
        getValue() {
          return findWidget(node, "uploaded_file")?.value || "";
        },
        setValue() {},
      });

      const width = Math.max(this.size?.[0] || 320, 360);
      const height = Math.max(this.size?.[1] || 260, 320);
      this.setSize([width, height]);
    };
  },
});

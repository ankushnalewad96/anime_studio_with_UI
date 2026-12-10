#!/usr/bin/env bash
# Download model files on first start (they live in a volume), then start ComfyUI.
set -e
if [ "${SKIP_MODEL_DOWNLOAD:-0}" != "1" ]; then
  python3 /opt/download_models.py --comfy-dir /opt/ComfyUI
fi
exec python3 main.py --listen 0.0.0.0 --port 8188 ${COMFYUI_ARGS:-}

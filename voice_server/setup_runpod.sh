#!/usr/bin/env bash
# Install and start the Anime Studio voice server on a RunPod pod (or any Linux GPU machine).
# Paste in the pod's Jupyter terminal:
#
#   curl -fsSL https://raw.githubusercontent.com/ankushnalewad96/anime_studio_with_UI/main/voice_server/setup_runpod.sh | bash
#
# The first run installs everything (10 to 20 minutes). Later runs only start the server, so run the
# same line again after you Start a stopped pod. The server listens on port 8000.
set -euo pipefail
BASE=${VOICE_DIR:-/workspace/voice-server}
REPO_RAW=${REPO_RAW:-https://raw.githubusercontent.com/ankushnalewad96/anime_studio_with_UI/main/voice_server}
PORT=${VOICE_PORT:-8000}
PY=$(command -v python3.12 || command -v python3)
export HF_HOME=${HF_HOME:-/workspace/hf-cache}
mkdir -p "$BASE" "$HF_HOME"
cd "$BASE"

for f in server.py indic_worker.py trainer.py; do
  curl -fsSL -o "$f" "$REPO_RAW/$f"
done

if [ ! -x "$BASE/venv-main/bin/python" ]; then
  echo "== Installing the main voice server (Qwen3-TTS + translation)..."
  "$PY" -m venv "$BASE/venv-main"
  "$BASE/venv-main/bin/pip" install -q --upgrade pip
  "$BASE/venv-main/bin/pip" install -q torch torchaudio
  "$BASE/venv-main/bin/pip" install -q qwen-tts fastapi "uvicorn[standard]" requests soundfile
fi
if [ ! -x "$BASE/venv-indic/bin/python" ]; then
  echo "== Installing the Indian-language voices (Indic Parler-TTS)..."
  "$PY" -m venv "$BASE/venv-indic"
  "$BASE/venv-indic/bin/pip" install -q --upgrade pip
  "$BASE/venv-indic/bin/pip" install -q torch
  "$BASE/venv-indic/bin/pip" install -q "git+https://github.com/huggingface/parler-tts.git" fastapi "uvicorn[standard]" soundfile
fi

if [ ! -x "$BASE/venv-train/bin/python" ]; then
  echo "== Installing the face trainer (ai-toolkit, MIT)..."
  [ -d "$BASE/ai-toolkit" ] || git clone --depth 1 https://github.com/ostris/ai-toolkit.git "$BASE/ai-toolkit"
  "$PY" -m venv "$BASE/venv-train"
  "$BASE/venv-train/bin/pip" install -q --upgrade pip
  "$BASE/venv-train/bin/pip" install -q torch torchvision
  "$BASE/venv-train/bin/pip" install -q -r "$BASE/ai-toolkit/requirements.txt" \
    || echo "!! The face trainer did not install fully; voices still work. Send the error above to support."
fi

if [ -z "${HF_TOKEN:-}" ]; then
  echo "!! HF_TOKEN is not set. Indian-language voices need it (see the setup guide). English and Mandarin still work."
fi

# Where ComfyUI keeps LoRAs (trained faces are copied there)
if [ -z "${COMFY_LORA_DIR:-}" ]; then
  CDIR=$(find /workspace -maxdepth 3 -type d -name ComfyUI 2>/dev/null | head -n 1)
  export COMFY_LORA_DIR="${CDIR:-/workspace/runpod-slim/ComfyUI}/models/loras"
fi
echo "== Trained faces go to $COMFY_LORA_DIR"

pkill -f "uvicorn server:app" 2>/dev/null || true
pkill -f "uvicorn indic_worker:app" 2>/dev/null || true
sleep 1
nohup "$BASE/venv-indic/bin/python" -m uvicorn indic_worker:app --host 127.0.0.1 --port 8011 > "$BASE/indic.log" 2>&1 &
nohup "$BASE/venv-main/bin/python" -m uvicorn server:app --host 0.0.0.0 --port "$PORT" > "$BASE/server.log" 2>&1 &
sleep 5
if curl -fsS -o /dev/null "http://127.0.0.1:$PORT/docs"; then
  echo "== Voice server is running on port $PORT."
  echo "   Its address is https://<your-pod-id>-$PORT.proxy.runpod.net (Connect -> HTTP Service [Port $PORT])."
  echo "   Models download the first time you make voices (about 25 GB), so the first job is slow."
else
  echo "!! The voice server did not start. Last lines of $BASE/server.log:"
  tail -n 30 "$BASE/server.log" || true
  exit 1
fi

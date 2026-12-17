#!/usr/bin/env bash
# Install and start the Anime Studio voice server on a RunPod pod (or any Linux GPU machine).
# Paste in the pod's Jupyter terminal:
#
#   curl -fsSL https://raw.githubusercontent.com/ankushnalewad96/anime_studio_with_UI/main/voice_server/setup_runpod.sh | bash
#
# The first run installs everything (10 to 20 minutes). Later runs only start the server, so run the
# same line again after you Start a stopped pod. The server listens on port 8000.
set -eo pipefail
BASE=${VOICE_DIR:-/workspace/voice-server}
REPO_RAW=${REPO_RAW:-https://raw.githubusercontent.com/ankushnalewad96/anime_studio_with_UI/main/voice_server}
PORT=${VOICE_PORT:-8000}
# Use the system Python, not the ComfyUI template's own venv, and ignore its pip pins
# (the ComfyUI image pins torch to its CUDA build, which made torchaudio impossible to install).
unset PIP_CONSTRAINT PIP_INDEX_URL PIP_EXTRA_INDEX_URL PIP_REQUIRE_VIRTUALENV PIP_CONFIG_FILE VIRTUAL_ENV
export PIP_CONFIG_FILE=/dev/null
PY=""
for c in /usr/bin/python3.12 /usr/bin/python3.11 /usr/local/bin/python3.12 /usr/bin/python3; do
  if [ -x "$c" ] && rm -rf /tmp/_venv_test && "$c" -m venv /tmp/_venv_test >/dev/null 2>&1; then PY=$c; break; fi
done
if [ -z "$PY" ]; then
  echo "== Installing python3-venv..."
  apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv >/dev/null
  PY=/usr/bin/python3
fi
rm -rf /tmp/_venv_test
echo "== Using $PY ($("$PY" --version))"
# PyTorch with CUDA 12.8 wheels runs on newer drivers (CUDA 13) too
TORCH_INDEX=${TORCH_INDEX:-https://download.pytorch.org/whl/cu128}

# make_venv NAME: recreate the venv if an earlier install did not finish
make_venv() {
  if [ ! -f "$BASE/$1/.ok" ]; then
    rm -rf "$BASE/$1"
    "$PY" -m venv "$BASE/$1"
    "$BASE/$1/bin/pip" install -q --upgrade pip
    return 0
  fi
  return 1
}
export HF_HOME=${HF_HOME:-/workspace/hf-cache}
mkdir -p "$BASE" "$HF_HOME"
cd "$BASE"

for f in server.py indic_worker.py trainer.py; do
  curl -fsSL -o "$f" "$REPO_RAW/$f"
done

if make_venv venv-main; then
  echo "== Installing the main voice server (Qwen3-TTS + translation)..."
  "$BASE/venv-main/bin/pip" install -q torch torchaudio --index-url "$TORCH_INDEX"
  "$BASE/venv-main/bin/pip" install -q qwen-tts fastapi "uvicorn[standard]" requests soundfile
  touch "$BASE/venv-main/.ok"
fi
if make_venv venv-indic; then
  echo "== Installing the Indian-language voices (Indic Parler-TTS)..."
  "$BASE/venv-indic/bin/pip" install -q torch torchaudio --index-url "$TORCH_INDEX"
  "$BASE/venv-indic/bin/pip" install -q "git+https://github.com/huggingface/parler-tts.git" fastapi "uvicorn[standard]" soundfile
  touch "$BASE/venv-indic/.ok"
fi

if make_venv venv-train; then
  echo "== Installing the face trainer (ai-toolkit, MIT)..."
  [ -d "$BASE/ai-toolkit" ] || git clone --depth 1 https://github.com/ostris/ai-toolkit.git "$BASE/ai-toolkit"
  if "$BASE/venv-train/bin/pip" install -q torch torchvision torchaudio --index-url "$TORCH_INDEX" && \
     "$BASE/venv-train/bin/pip" install -q -r "$BASE/ai-toolkit/requirements.txt"; then
    touch "$BASE/venv-train/.ok"
  else
    echo "!! The face trainer did not install fully; voices still work. Send the error above to support."
  fi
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

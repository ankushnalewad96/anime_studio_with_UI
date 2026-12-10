#!/usr/bin/env bash
# Turn any rented Linux GPU machine (RunPod, Vast.ai, Lambda, Colab Pro...)
# into an Anime Studio GPU server. Run it in the machine's terminal:
#
#   curl -fsSL https://raw.githubusercontent.com/<you>/<repo>/main/comfyui/setup_remote_gpu.sh | bash
#   (or copy this file over and run: bash setup_remote_gpu.sh)
#
# Then put the machine's public address for port 8188 into Anime Studio's
# Settings page (on RunPod it looks like https://<pod-id>-8188.proxy.runpod.net).
set -e
DIR=${COMFY_DIR:-$HOME/ComfyUI}
if [ ! -d "$DIR" ]; then
  git clone https://github.com/comfyanonymous/ComfyUI.git "$DIR"
fi
cd "$DIR"
python3 -m pip install -q -r requirements.txt
python3 -c "import torch; assert torch.cuda.is_available(), 'No NVIDIA GPU found'; print('GPU:', torch.cuda.get_device_name(0))"
curl -fsSL -o /tmp/download_models.py \
  "${MODELS_SCRIPT_URL:-https://raw.githubusercontent.com/ankushnalewad96/anime_studio_with_UI/main/comfyui/download_models.py}" \
  || cp "$(dirname "$0")/download_models.py" /tmp/download_models.py
python3 /tmp/download_models.py --comfy-dir "$DIR"
echo "Starting ComfyUI on port 8188..."
exec python3 main.py --listen 0.0.0.0 --port 8188

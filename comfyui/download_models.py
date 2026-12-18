"""Download the open-source model files ComfyUI needs for Anime Studio.

Works on Windows, Linux and Mac with plain Python 3 (no extra packages):

    python download_models.py --comfy-dir "C:\\ComfyUI"            # pictures + clips
    python download_models.py --comfy-dir /opt/ComfyUI --only image
    python download_models.py --comfy-dir /workspace/runpod-slim/ComfyUI --only video14      # fights, 24 GB GPU
    python download_models.py --comfy-dir /workspace/runpod-slim/ComfyUI --only image_qwen   # best pictures

All files are Apache 2.0 licensed (FLUX.2 [klein] 4B, Qwen3 4B text encoder,
Wan 2.2 TI2V 5B and I2V A14B, lightx2v 4-step LoRAs, UMT5 text encoder),
which allows a monetized channel.
"""
import argparse
import sys
import urllib.request
from pathlib import Path

MODELS = {
    "image": [
        ("diffusion_models", "flux-2-klein-4b-fp8.safetensors",
         "https://huggingface.co/black-forest-labs/FLUX.2-klein-4b-fp8/resolve/main/flux-2-klein-4b-fp8.safetensors"),
        ("text_encoders", "qwen_3_4b.safetensors",
         "https://huggingface.co/Comfy-Org/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors"),
        ("vae", "flux2-vae.safetensors",
         "https://huggingface.co/Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors"),
        ("upscale_models", "RealESRGAN_x4plus.safetensors",
         "https://huggingface.co/Comfy-Org/Real-ESRGAN_repackaged/resolve/main/RealESRGAN_x4plus.safetensors"),
    ],
    # Qwen-Image-Edit 2511: best pictures and faces, 24 GB GPU (about 30 GB). Only with --only image_qwen.
    "image_qwen": [
        ("diffusion_models", "qwen_image_edit_2511_fp8mixed.safetensors",
         "https://huggingface.co/Comfy-Org/Qwen-Image-Edit_ComfyUI/resolve/main/split_files/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors"),
        ("text_encoders", "qwen_2.5_vl_7b_fp8_scaled.safetensors",
         "https://huggingface.co/Comfy-Org/HunyuanVideo_1.5_repackaged/resolve/main/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors"),
        ("vae", "qwen_image_vae.safetensors",
         "https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors"),
        ("loras", "qwen-image-edit-2511-multiple-angles-lora.safetensors",
         "https://huggingface.co/fal/Qwen-Image-Edit-2511-Multiple-Angles-LoRA/resolve/main/qwen-image-edit-2511-multiple-angles-lora.safetensors"),
        ("loras", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
         "https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning/resolve/main/Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors"),
        ("upscale_models", "RealESRGAN_x4plus.safetensors",
         "https://huggingface.co/Comfy-Org/Real-ESRGAN_repackaged/resolve/main/RealESRGAN_x4plus.safetensors"),
    ],
    # Music (ACE-Step 1.5, MIT) and sound (Stable Audio Open 1.0). The app also asks the pod to fetch these itself.
    "audio": [
        ("checkpoints", "ace_step_1.5_turbo_aio.safetensors",
         "https://huggingface.co/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/main/checkpoints/ace_step_1.5_turbo_aio.safetensors"),
        ("checkpoints", "stable-audio-open-1.0.safetensors",
         "https://huggingface.co/Comfy-Org/stable-audio-open-1.0_repackaged/resolve/main/stable-audio-open-1.0.safetensors"),
        ("text_encoders", "t5-base.safetensors",
         "https://huggingface.co/ComfyUI-Wiki/t5-base/resolve/main/t5-base.safetensors"),
    ],
    # Lip sync (Wan 2.2 S2V 14B, Apache 2.0). The app also asks the pod to fetch these itself.
    "lipsync": [
        ("diffusion_models", "wan2.2_s2v_14B_fp8_scaled.safetensors",
         "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_s2v_14B_fp8_scaled.safetensors"),
        ("audio_encoders", "wav2vec2_large_english_fp16.safetensors",
         "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/audio_encoders/wav2vec2_large_english_fp16.safetensors"),
    ],
    "video": [
        ("diffusion_models", "wan2.2_ti2v_5B_fp16.safetensors",
         "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors"),
        ("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
         "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
        ("vae", "wan2.2_vae.safetensors",
         "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors"),
    ],
    # Wan 2.2 I2V A14B: best motion for fights (about 31 GB). Only with --only video14.
    "video14": [
        ("diffusion_models", "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
         "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"),
        ("diffusion_models", "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
         "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"),
        ("loras", "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
         "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"),
        ("loras", "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
         "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"),
        ("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
         "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
        ("vae", "wan_2.1_vae.safetensors", "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors"),
    ],
}


def _free_bytes(p: Path) -> int:
    """A RunPod network volume reports the whole cluster's free space, so there use your volume's size
    (VOLUME_GB, default 160) minus what /workspace already uses."""
    import os
    import shutil
    import subprocess

    usage = shutil.disk_usage(p)
    if usage.total < 50 * 10**12 or not str(p).startswith("/workspace"):
        return usage.free
    out = subprocess.run(["du", "-sb", "/workspace"], capture_output=True, text=True).stdout
    used = int(out.split()[0]) if out.strip() else 0
    return max(0, int(float(os.environ.get("VOLUME_GB", "160")) * 10**9) - used)


def download(url: str, dest: Path) -> None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    import shutil

    with urllib.request.urlopen(url) as r:
        total = int(r.headers.get("Content-Length") or 0)
        free = _free_bytes(dest.parent)
        if total and total + 2 * 2**30 > free:  # never fill the disk: that crashes ComfyUI and the voice server
            print(f"\n  {dest.name}: SKIPPED, not enough room ({free / 2**30:.0f} GB free, needs "
                  f"{total / 2**30:.0f} GB + 2 GB spare). Make the network volume bigger in RunPod Storage.")
            return
        try:
            _save(r, tmp, dest, total)
        except BaseException:
            tmp.unlink(missing_ok=True)  # no half-finished file left behind
            raise
    return


def _save(r, tmp: Path, dest: Path, total: int) -> None:
    with open(tmp, "wb") as f:
        done = 0
        while chunk := r.read(8 * 1024 * 1024):
            f.write(chunk)
            done += len(chunk)
            if total:
                sys.stdout.write(f"\r  {dest.name}: {done / 2**30:.2f} / {total / 2**30:.2f} GB")
                sys.stdout.flush()
    tmp.rename(dest)
    print()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--comfy-dir", required=True, help="Folder that contains ComfyUI's 'models' folder")
    ap.add_argument("--only", help="Sets to download, comma separated: image, image_qwen, video, video14")
    a = ap.parse_args()
    models_dir = Path(a.comfy_dir) / "models"
    if not models_dir.exists():
        sys.exit(f"Cannot find {models_dir}. Point --comfy-dir at your ComfyUI folder.")
    only = [x.strip() for x in a.only.split(",")] if a.only else []
    bad = [x for x in only if x not in MODELS]
    if bad:
        sys.exit(f"Unknown set: {', '.join(bad)}. Choose from: {', '.join(MODELS)}")
    for group, files in MODELS.items():
        if (only and group not in only) or (not only and group in ("video14", "image_qwen", "audio", "lipsync")):
            continue
        print(f"== {group} models")
        for folder, name, url in files:
            dest = models_dir / folder / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() and dest.stat().st_size > 0:
                print(f"  {name}: already there")
                continue
            download(url, dest)
    print("All model files are in place.")


if __name__ == "__main__":
    main()

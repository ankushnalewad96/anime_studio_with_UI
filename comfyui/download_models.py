"""Download the open-source model files ComfyUI needs for Anime Studio.

Works on Windows, Linux and Mac with plain Python 3 (no extra packages):

    python download_models.py --comfy-dir "C:\\ComfyUI"            # pictures + clips
    python download_models.py --comfy-dir /opt/ComfyUI --only image
    python download_models.py --comfy-dir /workspace/runpod-slim/ComfyUI --only video14   # fights, 24 GB GPU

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


def download(url: str, dest: Path) -> None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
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
    ap.add_argument("--only", choices=["image", "video", "video14"], help="Download only one set")
    a = ap.parse_args()
    models_dir = Path(a.comfy_dir) / "models"
    if not models_dir.exists():
        sys.exit(f"Cannot find {models_dir}. Point --comfy-dir at your ComfyUI folder.")
    for group, files in MODELS.items():
        if (a.only and group != a.only) or (not a.only and group == "video14"):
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

"""ComfyUI workflows in API format, built in code so they can be tested.

Built-in workflows (all Apache 2.0 models, fine for a monetized channel):

  flux2_klein_4b   FLUX.2 [klein] 4B: text-to-image plus up to 3 reference
                   pictures (your character masters) for consistent faces.
                   About 8 GB of VRAM with the FP8 file.
  wan22_ti2v_5b    Wan 2.2 TI2V 5B: turns a still into a 5 second clip.
                   Runs on 8 GB of VRAM with ComfyUI's offloading (slow), 12 GB+ is comfortable.

Custom workflows: export any workflow from ComfyUI with "Export (API)", put
placeholders in it ({{PROMPT}}, {{NEGATIVE}}, {{IMAGE_1}}..{{IMAGE_3}}, {{SEED}},
{{WIDTH}}, {{HEIGHT}}, {{FRAMES}}, {{FPS}}) and save it as
DATA_DIR/workflows/<name>.json. Then set IMAGE_WORKFLOW or VIDEO_WORKFLOW to
"custom:<name>".
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from ...config import get_settings


@dataclass(frozen=True)
class ModelFile:
    folder: str  # ComfyUI models/ sub folder
    filename: str
    url: str
    node: str  # loader node used to check it is installed
    field: str
    size: str


FLUX2_KLEIN_FILES = [
    ModelFile("diffusion_models", "flux-2-klein-4b-fp8.safetensors",
              "https://huggingface.co/black-forest-labs/FLUX.2-klein-4b-fp8/resolve/main/flux-2-klein-4b-fp8.safetensors",
              "UNETLoader", "unet_name", "3.8 GB"),
    ModelFile("text_encoders", "qwen_3_4b.safetensors",
              "https://huggingface.co/Comfy-Org/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors",
              "CLIPLoader", "clip_name", "7.5 GB"),
    ModelFile("vae", "flux2-vae.safetensors",
              "https://huggingface.co/Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors",
              "VAELoader", "vae_name", "0.3 GB"),
]

WAN22_5B_FILES = [
    ModelFile("diffusion_models", "wan2.2_ti2v_5B_fp16.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors",
              "UNETLoader", "unet_name", "10 GB"),
    ModelFile("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
              "CLIPLoader", "clip_name", "6.7 GB"),
    ModelFile("vae", "wan2.2_vae.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors",
              "VAELoader", "vae_name", "1.4 GB"),
]

# Wan 2.2 I2V A14B (Apache 2.0): two experts (high noise for motion, low noise for detail).
# Much better at fast, large movements (fights) than the 5B model. Needs a 24 GB GPU.
# The 4-step "Lightning" LoRAs (lightx2v, Apache 2.0) make it about 6x faster but calmer.
WAN22_14B_FILES = [
    ModelFile("diffusion_models", "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
              "UNETLoader", "unet_name", "14.3 GB"),
    ModelFile("diffusion_models", "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
              "UNETLoader", "unet_name", "14.3 GB"),
    ModelFile("loras", "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
              "LoraLoaderModelOnly", "lora_name", "1.2 GB"),
    ModelFile("loras", "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
              "LoraLoaderModelOnly", "lora_name", "1.2 GB"),
    WAN22_5B_FILES[1],  # same UMT5 text encoder
    ModelFile("vae", "wan_2.1_vae.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors",
              "VAELoader", "vae_name", "0.25 GB"),
]

UPSCALE_FILE = ModelFile("upscale_models", "RealESRGAN_x4plus.safetensors",
                         "https://huggingface.co/Comfy-Org/Real-ESRGAN_repackaged/resolve/main/RealESRGAN_x4plus.safetensors",
                         "UpscaleModelLoader", "model_name", "0.07 GB")

# Qwen-Image-Edit 2511 (Apache 2.0): much better pictures and character consistency. 24 GB GPU.
QWEN_EDIT_FILES = [
    ModelFile("diffusion_models", "qwen_image_edit_2511_fp8mixed.safetensors",
              "https://huggingface.co/Comfy-Org/Qwen-Image-Edit_ComfyUI/resolve/main/split_files/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors",
              "UNETLoader", "unet_name", "20.5 GB"),
    ModelFile("text_encoders", "qwen_2.5_vl_7b_fp8_scaled.safetensors",
              "https://huggingface.co/Comfy-Org/HunyuanVideo_1.5_repackaged/resolve/main/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors",
              "CLIPLoader", "clip_name", "8.7 GB"),
    ModelFile("vae", "qwen_image_vae.safetensors",
              "https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors",
              "VAELoader", "vae_name", "0.25 GB"),
    ModelFile("loras", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
              "https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning/resolve/main/Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
              "LoraLoaderModelOnly", "lora_name", "0.8 GB"),
]
# Multiple-angles LoRA for Qwen-Image-Edit 2511 (Apache 2.0): turns the camera around the person in
# picture 1 ("<sks> left side view eye-level shot wide shot"), for real front/side/back views.
# Optional: without it the views are asked for in words.
QWEN_ANGLES_FILE = ModelFile(
    "loras", "qwen-image-edit-2511-multiple-angles-lora.safetensors",
    "https://huggingface.co/fal/Qwen-Image-Edit-2511-Multiple-Angles-LoRA/resolve/main/qwen-image-edit-2511-multiple-angles-lora.safetensors",
    "LoraLoaderModelOnly", "lora_name", "small")

WORKFLOW_FILES = {"flux2_klein_4b": FLUX2_KLEIN_FILES, "qwen_edit_2511": QWEN_EDIT_FILES, "wan22_ti2v_5b": WAN22_5B_FILES,
                  "wan22_i2v_14b": WAN22_14B_FILES}

# Extra things to avoid in fight clips (Wan reads English too).
ACTION_NEGATIVE = (
    "slow motion, frozen pose, stiff body, floating limbs, extra arms, extra legs, merged bodies, "
    "face changing, outfit changing, blurry smear, jitter, characters sliding without contact"
)

# Wan's standard negative prompt (the model was trained with Chinese negatives).
STATIC_NEGATIVE = (
    "frozen character, still image, slideshow, only the camera moves, mannequin, stiff pose, no facial expression, "
    "blurry, low resolution, face changing, outfit changing"
)

WAN_NEGATIVE = (
    "色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，"
    "JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，"
    "手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走"
)


def _snap(v: int, step: int) -> int:
    return max(step, int(round(v / step)) * step)


UPSCALE_MODEL = "RealESRGAN_x4plus.safetensors"


def add_upscale(g: dict, src: list, width: int, height: int) -> list:
    """Real-ESRGAN x4 (BSD-3) then resize to the final video size: sharper than plain resizing."""
    g["up_model"] = {"class_type": "UpscaleModelLoader", "inputs": {"model_name": UPSCALE_MODEL}}
    g["up"] = {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["up_model", 0], "image": src}}
    g["up_size"] = {"class_type": "ImageScale", "inputs": {
        "image": ["up", 0], "upscale_method": "lanczos", "width": width, "height": height, "crop": "center"}}
    return ["up_size", 0]


def flux2_klein_graph(prompt: str, ref_images: list[str], width: int, height: int,
                      steps: int = 4, seed: int = 0, prefix: str = "anime_studio/img",
                      low_vram: bool = False, upscale_to: tuple[int, int] | None = None) -> tuple[dict, str]:
    """FLUX.2 [klein] 4B distilled. Each reference picture is VAE-encoded and
    chained with ReferenceLatent, as in the official ComfyUI template.

    low_vram: the 7.5 GB text encoder runs from normal RAM on the CPU (needs
    about 16 GB of system RAM), so only the 3.8 GB picture model sits on the GPU,
    and reference pictures are made smaller."""
    width, height = _snap(width, 16), _snap(height, 16)
    g: dict = {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux-2-klein-4b-fp8.safetensors", "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "flux2",
                                                    "device": "cpu" if low_vram else "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["clip", 0]}},
        "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}},
    }
    pos, neg = ["pos", 0], ["neg", 0]
    mp = 1.0 if len(ref_images) <= 1 else 0.6
    if low_vram:
        mp = 0.5 if len(ref_images) <= 1 else 0.35
    for i, name in enumerate(ref_images[:3]):
        g[f"load{i}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        g[f"scale{i}"] = {"class_type": "ImageScaleToTotalPixels",
                          "inputs": {"image": [f"load{i}", 0], "upscale_method": "lanczos", "megapixels": mp, "resolution_steps": 16}}
        g[f"enc{i}"] = {"class_type": "VAEEncode", "inputs": {"pixels": [f"scale{i}", 0], "vae": ["vae", 0]}}
        g[f"refp{i}"] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": pos, "latent": [f"enc{i}", 0]}}
        g[f"refn{i}"] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": neg, "latent": [f"enc{i}", 0]}}
        pos, neg = [f"refp{i}", 0], [f"refn{i}", 0]
    g.update({
        "latent": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "sigmas": {"class_type": "Flux2Scheduler", "inputs": {"steps": steps, "width": width, "height": height}},
        "sampler": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "guider": {"class_type": "CFGGuider", "inputs": {"model": ["unet", 0], "positive": pos, "negative": neg, "cfg": 1.0}},
        "sample": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["noise", 0], "guider": ["guider", 0], "sampler": ["sampler", 0],
            "sigmas": ["sigmas", 0], "latent_image": ["latent", 0]}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sample", 0], "vae": ["vae", 0]}},
    })
    out = add_upscale(g, ["decode", 0], *upscale_to) if upscale_to else ["decode", 0]
    g["save"] = {"class_type": "SaveImage", "inputs": {"images": out, "filename_prefix": prefix}}
    return g, "save"


# Music: ACE-Step 1.5 turbo (MIT licence) -- instrumental film-score tracks for each scene.
ACE_STEP_FILE = ModelFile(
    "checkpoints", "ace_step_1.5_turbo_aio.safetensors",
    "https://huggingface.co/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/main/checkpoints/ace_step_1.5_turbo_aio.safetensors",
    "CheckpointLoaderSimple", "ckpt_name", "9.3 GB")
# Sound effects and room sound: Stable Audio Open 1.0 (Stability AI Community Licence: free for
# commercial use while yearly revenue is under 1 million US dollars).
SAO_FILES = [
    ModelFile("checkpoints", "stable-audio-open-1.0.safetensors",
              "https://huggingface.co/Comfy-Org/stable-audio-open-1.0_repackaged/resolve/main/stable-audio-open-1.0.safetensors",
              "CheckpointLoaderSimple", "ckpt_name", "4.5 GB"),
    ModelFile("text_encoders", "t5-base.safetensors",
              "https://huggingface.co/ComfyUI-Wiki/t5-base/resolve/main/t5-base.safetensors",
              "CLIPLoader", "clip_name", "0.85 GB"),
]


def ace_step_graph(tags: str, seconds: float, seed: int = 0, bpm: int = 90, keyscale: str = "C major",
                   prefix: str = "anime_studio/music") -> tuple[dict, str]:
    """ACE-Step 1.5 turbo, as in the official ComfyUI template, instrumental (no lyrics)."""
    g = {
        "ckpt": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ACE_STEP_FILE.filename}},
        "shift": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["ckpt", 0], "shift": 3}},
        "enc": {"class_type": "TextEncodeAceStepAudio1.5", "inputs": {
            "clip": ["ckpt", 1], "tags": tags, "lyrics": "[Instrumental]", "seed": seed, "bpm": bpm,
            "duration": float(seconds), "timesignature": "4", "language": "en", "keyscale": keyscale,
            "generate_audio_codes": True, "cfg_scale": 2.0, "temperature": 0.85, "top_p": 0.9, "top_k": 0,
            "min_p": 0.0}},
        "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["enc", 0]}},
        "latent": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": float(seconds), "batch_size": 1}},
        "ksampler": {"class_type": "KSampler", "inputs": {
            "model": ["shift", 0], "positive": ["enc", 0], "negative": ["neg", 0], "latent_image": ["latent", 0],
            "seed": seed, "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "decode": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["ksampler", 0], "vae": ["ckpt", 2]}},
        "save": {"class_type": "SaveAudio", "inputs": {"audio": ["decode", 0], "filename_prefix": prefix}},
    }
    return g, "save"


def stable_audio_graph(prompt: str, seconds: float, seed: int = 0, negative: str = "music, speech, voice",
                       prefix: str = "anime_studio/sfx") -> tuple[dict, str]:
    """Stable Audio Open 1.0, as in the official ComfyUI template (sound effects and room sound)."""
    g = {
        "ckpt": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": SAO_FILES[0].filename}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": SAO_FILES[1].filename, "type": "stable_audio",
                                                         "device": "default"}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": negative}},
        "latent": {"class_type": "EmptyLatentAudio", "inputs": {"seconds": float(min(47.0, seconds)), "batch_size": 1}},
        "ksampler": {"class_type": "KSampler", "inputs": {
            "model": ["ckpt", 0], "positive": ["pos", 0], "negative": ["neg", 0], "latent_image": ["latent", 0],
            "seed": seed, "steps": 50, "cfg": 4.98, "sampler_name": "dpmpp_3m_sde_gpu", "scheduler": "exponential",
            "denoise": 1.0}},
        "decode": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["ksampler", 0], "vae": ["ckpt", 2]}},
        "save": {"class_type": "SaveAudio", "inputs": {"audio": ["decode", 0], "filename_prefix": prefix}},
    }
    return g, "save"


# Lip sync: Wan 2.2 S2V 14B (speech-to-video, Apache 2.0). The mouth follows the voice line.
WAN_S2V_FILES = [
    ModelFile("diffusion_models", "wan2.2_s2v_14B_fp8_scaled.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_s2v_14B_fp8_scaled.safetensors",
              "UNETLoader", "unet_name", "15.3 GB"),
    ModelFile("audio_encoders", "wav2vec2_large_english_fp16.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/audio_encoders/wav2vec2_large_english_fp16.safetensors",
              "AudioEncoderLoader", "audio_encoder_name", "0.6 GB"),
    ModelFile("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
              "CLIPLoader", "clip_name", "6.3 GB"),
    ModelFile("vae", "wan_2.1_vae.safetensors",
              "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors",
              "VAELoader", "vae_name", "0.25 GB"),
]


def wan22_s2v_graph(prompt: str, image: str, audio: str, width: int, height: int, length: int = 77,
                    seed: int = 0, negative: str = "", steps: int = 20, cfg: float = 6.0,
                    prefix: str = "anime_studio/talk") -> tuple[dict, str]:
    """Wan 2.2 S2V, one 77-frame part as in the official ComfyUI template (about 4.8 s at 16 fps),
    including its fix for an over-baked first frame (double the first frame, drop it after decoding)."""
    width, height = _snap(width, 16), _snap(height, 16)
    length = max(5, min(77, (length - 1) // 4 * 4 + 1))
    g = {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": WAN_S2V_FILES[0].filename, "weight_dtype": "default"}},
        "shift": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["unet", 0], "shift": 8}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": WAN_S2V_FILES[2].filename, "type": "wan",
                                                         "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": WAN_S2V_FILES[3].filename}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": negative or WAN_NEGATIVE}},
        "aenc": {"class_type": "AudioEncoderLoader", "inputs": {"audio_encoder_name": WAN_S2V_FILES[1].filename}},
        "audio": {"class_type": "LoadAudio", "inputs": {"audio": audio}},
        "aout": {"class_type": "AudioEncoderEncode", "inputs": {"audio_encoder": ["aenc", 0], "audio": ["audio", 0]}},
        "img": {"class_type": "LoadImage", "inputs": {"image": image}},
        "s2v": {"class_type": "WanSoundImageToVideo", "inputs": {
            "positive": ["pos", 0], "negative": ["neg", 0], "vae": ["vae", 0], "width": width, "height": height,
            "length": length, "batch_size": 1, "audio_encoder_output": ["aout", 0], "ref_image": ["img", 0]}},
        "ksampler": {"class_type": "KSampler", "inputs": {
            "model": ["shift", 0], "positive": ["s2v", 0], "negative": ["s2v", 1], "latent_image": ["s2v", 2],
            "seed": seed, "steps": steps, "cfg": cfg, "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0}},
        "cut": {"class_type": "LatentCut", "inputs": {"samples": ["ksampler", 0], "dim": "t", "index": 0, "amount": 1}},
        "cat": {"class_type": "LatentConcat", "inputs": {"samples1": ["cut", 0], "samples2": ["ksampler", 0], "dim": "t"}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["cat", 0], "vae": ["vae", 0]}},
        "trim": {"class_type": "ImageFromBatch", "inputs": {"image": ["decode", 0], "batch_index": 3, "length": 4096}},
        "video": {"class_type": "CreateVideo", "inputs": {"images": ["trim", 0], "fps": 16.0}},
        "save": {"class_type": "SaveVideo", "inputs": {
            "video": ["video", 0], "filename_prefix": prefix, "format": "mp4", "format.codec": "auto"}},
    }
    return g, "save"


def qwen_edit_graph(prompt: str, ref_images: list[str], width: int, height: int, steps: int = 20,
                    seed: int = 0, fast: bool = False, prefix: str = "anime_studio/img",
                    upscale_to: tuple[int, int] | None = None, negative: str = "",
                    loras: list[tuple[str, float]] | None = None, angles: bool = False) -> tuple[dict, str]:
    """Qwen-Image-Edit 2511 (Apache 2.0, 20B) making a new picture from up to 3 reference pictures
    (the characters' masters), as in the official ComfyUI template but starting from an empty
    16:9 latent. Needs a 24 GB GPU. fast=True uses the 4-step Lightning LoRA (Apache 2.0)."""
    width, height = _snap(width, 16), _snap(height, 16)
    g: dict = {
        "unet": {"class_type": "UNETLoader", "inputs": {
            "unet_name": "qwen_image_edit_2511_fp8mixed.safetensors", "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
        "shift": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["unet", 0], "shift": 3.1}},
        "norm": {"class_type": "CFGNorm", "inputs": {"model": ["shift", 0], "strength": 1.0}},
    }
    model = ["norm", 0]
    for i, (name, strength) in enumerate(loras or []):  # trained character faces
        g[f"face{i}"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": model, "lora_name": name, "strength_model": strength}}
        model = [f"face{i}", 0]
    if angles:
        g["angles"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": model, "lora_name": QWEN_ANGLES_FILE.filename, "strength_model": 0.9}}
        model = ["angles", 0]
    if fast:
        g["lora"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": model, "lora_name": "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
            "strength_model": 1.0}}
        model, steps, cfg = ["lora", 0], 4, 1.0
    else:
        cfg = 4.0
    imgs = {}
    for i, name in enumerate(ref_images[:3]):
        g[f"load{i}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        imgs[f"image{i + 1}"] = [f"load{i}", 0]
    g["enc_pos"] = {"class_type": "TextEncodeQwenImageEditPlus", "inputs": {
        "clip": ["clip", 0], "vae": ["vae", 0], "prompt": prompt, **imgs}}
    g["enc_neg"] = {"class_type": "TextEncodeQwenImageEditPlus", "inputs": {
        "clip": ["clip", 0], "vae": ["vae", 0], "prompt": negative, **imgs}}
    g["pos"] = {"class_type": "FluxKontextMultiReferenceLatentMethod", "inputs": {
        "conditioning": ["enc_pos", 0], "reference_latents_method": "index_timestep_zero"}}
    g["neg"] = {"class_type": "FluxKontextMultiReferenceLatentMethod", "inputs": {
        "conditioning": ["enc_neg", 0], "reference_latents_method": "index_timestep_zero"}}
    g["latent"] = {"class_type": "EmptySD3LatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}}
    g["ksampler"] = {"class_type": "KSampler", "inputs": {
        "model": model, "positive": ["pos", 0], "negative": ["neg", 0], "latent_image": ["latent", 0],
        "seed": seed, "steps": steps, "cfg": cfg, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}}
    g["decode"] = {"class_type": "VAEDecode", "inputs": {"samples": ["ksampler", 0], "vae": ["vae", 0]}}
    out = add_upscale(g, ["decode", 0], *upscale_to) if upscale_to else ["decode", 0]
    g["save"] = {"class_type": "SaveImage", "inputs": {"images": out, "filename_prefix": prefix}}
    return g, "save"


def wan22_5b_graph(prompt: str, start_image: str, width: int, height: int, frames: int, fps: int,
                   steps: int = 20, seed: int = 0, negative: str = WAN_NEGATIVE,
                   prefix: str = "anime_studio/clip") -> tuple[dict, str]:
    """Wan 2.2 TI2V 5B image-to-video, as in the official ComfyUI template."""
    width, height = _snap(width, 32), _snap(height, 32)
    frames = ((max(frames, 5) - 1) // 4) * 4 + 1
    g = {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_ti2v_5B_fp16.safetensors", "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
        "shift": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["unet", 0], "shift": 8.0}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["clip", 0]}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["clip", 0]}},
        "img": {"class_type": "LoadImage", "inputs": {"image": start_image}},
        "latent": {"class_type": "Wan22ImageToVideoLatent", "inputs": {
            "vae": ["vae", 0], "width": width, "height": height, "length": frames, "batch_size": 1,
            "start_image": ["img", 0]}},
        "ksampler": {"class_type": "KSampler", "inputs": {
            "model": ["shift", 0], "positive": ["pos", 0], "negative": ["neg", 0], "latent_image": ["latent", 0],
            "seed": seed, "steps": steps, "cfg": 5.0, "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["ksampler", 0], "vae": ["vae", 0]}},
        "video": {"class_type": "CreateVideo", "inputs": {"images": ["decode", 0], "fps": float(fps)}},
        "save": {"class_type": "SaveVideo", "inputs": {
            "video": ["video", 0], "filename_prefix": prefix, "format": "mp4", "format.codec": "auto"}},
    }
    return g, "save"


def wan22_14b_graph(prompt: str, start_image: str, width: int, height: int, frames: int, fps: int,
                    steps: int = 20, seed: int = 0, negative: str = WAN_NEGATIVE, mode: str = "full",
                    end_image: str | None = None, prefix: str = "anime_studio/clip",
                    fast: bool | None = None) -> tuple[dict, str]:
    """Wan 2.2 I2V A14B, as in the official ComfyUI templates (image-to-video and first-last-frame).

    mode "full": 20 steps, cfg 3.5 on both experts (best motion and detail).
    mode "hybrid": the high-noise expert (which decides the motion) runs without the Lightning LoRA at
        full cfg for the first half of an 8-step schedule, then the low-noise expert finishes in 2
        Lightning steps. About 4 times faster than "full", and the motion is kept.
    mode "fast": 4-step Lightning LoRAs on both (cheapest, calmest motion).
    end_image makes the clip move from the start picture to the end picture."""
    if fast is not None:  # older callers
        mode = "fast" if fast else "full"
    width, height = _snap(width, 16), _snap(height, 16)
    frames = ((max(frames, 5) - 1) // 4) * 4 + 1
    if mode == "fast":
        steps, cfg = 4, 1.0
    elif mode == "hybrid":
        steps, cfg = 8, 3.5
    else:
        cfg = 3.5
    split = max(1, steps // 2)
    g: dict = {
        "unet_hi": {"class_type": "UNETLoader", "inputs": {
            "unet_name": "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors", "weight_dtype": "default"}},
        "unet_lo": {"class_type": "UNETLoader", "inputs": {
            "unet_name": "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors", "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "wan_2.1_vae.safetensors"}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["clip", 0]}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["clip", 0]}},
        "img": {"class_type": "LoadImage", "inputs": {"image": start_image}},
    }
    hi, lo = ["unet_hi", 0], ["unet_lo", 0]
    if mode == "fast":
        g["lora_hi"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": hi, "lora_name": "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", "strength_model": 1.0}}
        hi = ["lora_hi", 0]
    if mode in ("fast", "hybrid"):
        g["lora_lo"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": lo, "lora_name": "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", "strength_model": 1.0}}
        lo = ["lora_lo", 0]
    shift = 8.0  # as in the official Wan 2.2 14B image-to-video template
    g["shift_hi"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": hi, "shift": shift}}
    g["shift_lo"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": lo, "shift": shift}}
    cond = {"positive": ["pos", 0], "negative": ["neg", 0], "vae": ["vae", 0],
            "width": width, "height": height, "length": frames, "batch_size": 1, "start_image": ["img", 0]}
    if end_image:
        g["img_end"] = {"class_type": "LoadImage", "inputs": {"image": end_image}}
        g["cond"] = {"class_type": "WanFirstLastFrameToVideo", "inputs": {**cond, "end_image": ["img_end", 0]}}
    else:
        g["cond"] = {"class_type": "WanImageToVideo", "inputs": cond}
    common = {"positive": ["cond", 0], "negative": ["cond", 1], "steps": steps, "cfg": cfg,
              "sampler_name": "euler", "scheduler": "simple"}
    g["k_hi"] = {"class_type": "KSamplerAdvanced", "inputs": {
        **common, "model": ["shift_hi", 0], "latent_image": ["cond", 2], "add_noise": "enable", "noise_seed": seed,
        "start_at_step": 0, "end_at_step": split, "return_with_leftover_noise": "enable"}}
    lo_steps = {"steps": 4, "cfg": 1.0, "start_at_step": 2} if mode == "hybrid" else {"start_at_step": split}
    # hybrid: step 2 of 4 has the same noise level as step 4 of 8 (simple scheduler), so the hand-over matches
    g["k_lo"] = {"class_type": "KSamplerAdvanced", "inputs": {
        **common, "model": ["shift_lo", 0], "latent_image": ["k_hi", 0], "add_noise": "disable", "noise_seed": 0,
        "end_at_step": 10000, "return_with_leftover_noise": "disable", **lo_steps}}
    g["decode"] = {"class_type": "VAEDecode", "inputs": {"samples": ["k_lo", 0], "vae": ["vae", 0]}}
    g["video"] = {"class_type": "CreateVideo", "inputs": {"images": ["decode", 0], "fps": float(fps)}}
    g["save"] = {"class_type": "SaveVideo", "inputs": {
        "video": ["video", 0], "filename_prefix": prefix, "format": "mp4", "format.codec": "auto"}}
    return g, "save"


# ---------------------------------------------------------------------------
# Custom workflows with {{PLACEHOLDERS}}
# ---------------------------------------------------------------------------
_NUMERIC = {"{{SEED}}", "{{WIDTH}}", "{{HEIGHT}}", "{{FRAMES}}", "{{FPS}}", "{{STEPS}}"}


def fill_custom(graph: dict, values: dict[str, object]) -> tuple[dict, str]:
    def sub(v):
        if isinstance(v, str):
            if v in _NUMERIC and v in values:
                return values[v]
            for k, val in values.items():
                v = v.replace(k, str(val))
            return v
        if isinstance(v, list):
            return [sub(x) for x in v]
        if isinstance(v, dict):
            return {k: sub(x) for k, x in v.items()}
        return v

    filled = sub(graph)
    out = [nid for nid, n in filled.items() if n.get("class_type", "").startswith(("Save", "VHS_VideoCombine"))]
    if not out:
        raise ValueError("Custom workflow has no Save node")
    return filled, out[-1]


def load_custom(name: str) -> dict:
    p = get_settings().data_dir / "workflows" / f"{name}.json"
    if not p.exists():
        raise FileNotFoundError(f"Custom workflow not found: {p}")
    return json.loads(p.read_text())

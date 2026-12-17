# Models and licenses

Checked in December 2026. Licenses can change, so check a model's page before you switch to a new version.

## Used by Anime Studio (all allow a monetized channel)

| Job | Model | License | Notes |
|---|---|---|---|
| Pictures + character consistency | **FLUX.2 [klein] 4B** (FP8) | Apache 2.0 | Text-to-image and multi-reference editing in one model; about 8 GB of VRAM |
| Text encoder for pictures | Qwen3 4B | Apache 2.0 | |
| Clips (image to video) | **Wan 2.2 TI2V 5B** | Apache 2.0 | 720p, 24 fps, 5 s; runs on 8 GB with offloading, 12 GB+ is comfortable |
| Fight clips | **Wan 2.2 I2V A14B** (fp8) + start/end frame | Apache 2.0 | Best motion; 832x480, 16 fps, 5 s; 24 GB GPU (rented RTX 4090) |
| Best pictures (rented GPU) | **Qwen-Image-Edit 2511** (fp8) + Lightning 4-step LoRA | Apache 2.0 | Up to 3 master pictures as references; much better faces and detail; 24 GB GPU |
| Front/side/back views | **Qwen-Image-Edit 2511 Multiple-Angles LoRA** (fal) | Apache 2.0 | Turns the camera around the person for real side and back views; this PC downloads it and sends it to the pod by itself |
| Scene music | **ACE-Step 1.5 turbo** | MIT | Instrumental music per scene, mood guessed from the scene; the pod downloads it by itself (9.3 GB) |
| Room sound and sound effects | **Stable Audio Open 1.0** | Stability AI Community Licence (free for commercial use under 1 million US dollars yearly revenue) | Looped background sound per place and the script's SFX lines; the pod downloads it by itself (5.4 GB) |
| Lip sync | **Wan 2.2 S2V 14B** (speech-to-video) | Apache 2.0 | Talking shots (a character on screen, not the narrator) get a clip whose mouth follows the voice; up to about 5 seconds a line; the pod downloads it by itself (15.9 GB) |
| Voices with emotion (GPU) | **Qwen3-TTS 1.7B CustomVoice** | Apache 2.0 | English, Mandarin (+8 more); acting note per line |
| Indian-language voices (GPU) | **Indic Parler-TTS** (AI4Bharat) | Apache 2.0 | Hindi, Tamil, Telugu, Bengali and more; named voices |
| Script translation (GPU) | **Qwen3 8B** | Apache 2.0 | Dub scripts and acting notes; editable in the app |
| Picture sharpening | **Real-ESRGAN x4plus** | BSD-3 | Upscales every picture to 1920x1080 |
| Fast 14B clips | **Wan 2.2 Lightning 4-step LoRAs** (lightx2v) | Apache 2.0 | About 6x faster, calmer motion; "14B fast" uses it everywhere, "14B smart" only for the final detail steps of calm shots |
| Text encoder for clips | UMT5-XXL (FP8) | Apache 2.0 | |
| Voices | **Kokoro 82M** | Apache 2.0 | Runs on the CPU; 27 English voices |
| Subtitle timing | **faster-whisper** with Whisper `base.en` | MIT | Runs on the CPU |
| Editing | FFmpeg | LGPL/GPL | Used as a program; no effect on your videos |
| GPU server | ComfyUI | GPL-3.0 | Used as a separate program; no effect on your videos |
| Subtitle font | Poppins ExtraBold | SIL Open Font License | |

## Flagged: not used, because the license does not fit (or only fits with conditions)

| Model | Why it is flagged |
|---|---|
| FLUX.2 [dev], FLUX.2 [klein] **9B** | FLUX Non-Commercial License: the weights may not be used commercially |
| FLUX 3 Image Klein | FLUX Kommunity License: free only under 5M USD yearly revenue. Fine for you today, but not open source |
| Qwen-Image 2.1 | Qwen Research License: research only |
| LTX-2.5 | Free only under 10M USD yearly revenue; not open source |
| HunyuanVideo 1.5, HunyuanImage 3.0 | License does not apply in the EU, UK or South Korea |
| MiniMax H3 | License excludes the US, EU, UK and South Korea |
| XTTS-v2 (Coqui) | Coqui Public Model License: non-commercial |
| F5-TTS (official weights) | CC BY-NC: non-commercial |

## Good open alternatives (also Apache 2.0)

- **Qwen-Image-Edit-2511**: stronger multi-character editing (up to 3 references), needs about 20 GB+ VRAM.
  Use it as a custom workflow.
- **Z-Image-Turbo**: fast text-to-image, but no reference pictures, so weaker for consistent characters.
- **Wan 2.2 I2V A14B**: now built in (Settings, clip model). See FIGHT_SCENES.md.
- **Chatterbox** (MIT): voice cloning and emotion control, if you want custom voices later.

## YouTube

Monetization also depends on YouTube's own rules, not only on licenses: mark AI visuals as **Altered content: Yes**
when you upload, and keep each episode an original story with your own script and editing, so it is not treated as
mass-produced or repetitive content.

## Sources

- Image models and licenses: https://vdf.ai/blog/best-local-image-generation-models/ (October 2026)
- Video models and licenses: https://vdf.ai/blog/best-local-video-generation-models/ (November 2026)
- FLUX 3 Klein, Qwen-Image-Edit-2511: https://www.ainvfx.com/blog/open-image-models-in-comfyui-flux-3-image-klein-moss-image-and-more/
- Official ComfyUI workflow templates: https://github.com/Comfy-Org/workflow_templates
- Colab rules: https://research.google.com/colaboratory/faq.html
| Face training | **ai-toolkit** (Ostris) trains a LoRA for Qwen-Image-Edit 2511 per character | MIT (tool); the LoRA is yours | Runs on the pod, once per character |
| Quality check | **YuNet** face detector, **SFace** face recognizer (OpenCV Zoo) | MIT / Apache 2.0 | Runs on your PC |

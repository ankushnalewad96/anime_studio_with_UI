"""Settings that can be changed from the web UI (stored in the database) and
fall back to environment variables."""
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Setting

EDITABLE = ("gen_backend", "comfyui_urls", "comfyui_video_urls", "clip_mode", "low_vram",
            "comfyui_password", "comfyui_video_password", "video_model", "image_model", "upscale", "clip_hd", "auto_check", "auto_train", "clip_takes", "face_takes", "auto_fix", "auto_sound", "auto_lipsync", "auto_director", "extend_clips", "smooth_motion",
            "gpu_price_per_hour",
            "voice_url", "voice_password")
SECRET = ("comfyui_password", "comfyui_video_password", "voice_password")  # never sent back to the browser


def runtime_value(db: Session, key: str):
    row = db.get(Setting, key)
    if row is not None and row.value not in (None, ""):
        return row.value
    return getattr(get_settings(), key)


def set_runtime_value(db: Session, key: str, value) -> None:
    if key not in EDITABLE:
        raise KeyError(key)
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value))
    else:
        row.value = value
    db.commit()

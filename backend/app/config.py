"""All settings come from environment variables (see .env.example)."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Storage and database
    data_dir: Path = Path("./data")
    database_url: str = "sqlite:///./data/anime_studio.db"

    # Job queue. "redis" in production (Docker Compose), "inline" runs jobs
    # immediately inside the API process (handy for tests and quick demos).
    queue_mode: str = "redis"
    redis_url: str = "redis://localhost:6379/0"

    # Generation backend: "comfyui" (real models on a GPU) or "mock"
    # (placeholder pictures, lets you test the whole pipeline without a GPU).
    gen_backend: str = "comfyui"
    # One or more ComfyUI servers, comma separated. Local, rented or free GPU.
    comfyui_urls: str = "http://localhost:8188"
    # Optional extra header for ComfyUI servers behind a login, "Name: value".
    comfyui_auth_header: str = ""
    comfyui_password: str = ""  # e.g. RunPod's COMFYUI_PASSWORD for the picture server
    comfyui_video_password: str = ""  # same, for the clip server (COMFYUI_VIDEO_URLS)
    # Optional separate ComfyUI server(s) just for clips (e.g. a rented GPU),
    # while pictures are made on your own PC. Empty = use COMFYUI_URLS.
    comfyui_video_urls: str = ""
    comfyui_timeout_s: int = 3600

    # Small GPU (6-8 GB): keeps the picture model's text encoder in normal RAM,
    # uses smaller reference pictures and caps the picture size at 1280x720.
    low_vram: bool = False
    # How motion shots move: "ai" = Wan 2.2 clips on a GPU,
    # "zoom" = camera zoom/pan effect made with FFmpeg (no GPU, like CapCut keyframes).
    clip_mode: str = "ai"

    # Image model (FLUX.2 [klein] 4B, Apache 2.0)
    image_workflow: str = "flux2_klein_4b"
    image_width: int = 1536
    image_height: int = 864
    image_steps: int = 4

    # Video model (Wan 2.2 TI2V 5B, Apache 2.0)
    video_workflow: str = "wan22_ti2v_5b"
    video_width: int = 1280
    video_height: int = 704
    video_frames: int = 121  # 121 frames at 24 fps = 5 seconds
    video_fps: int = 24
    video_steps: int = 20

    # Voice (Kokoro 82M, Apache 2.0) and subtitles (faster-whisper, MIT)
    tts_backend: str = "kokoro"  # or "silent" for tests
    whisper_model: str = "base.en"
    use_whisper: bool = True

    # Output video
    out_width: int = 1920
    out_height: int = 1080
    out_fps: int = 30

    cors_origins: str = "*"

    @property
    def comfyui_url_list(self) -> list[str]:
        return [u.strip().rstrip("/") for u in self.comfyui_urls.split(",") if u.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return s

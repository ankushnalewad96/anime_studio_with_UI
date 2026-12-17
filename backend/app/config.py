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
    # Voice server (voice_server/ in the repo) on the GPU pod: emotional voices, dubs, translation
    voice_url: str = ""
    voice_password: str = ""
    comfyui_timeout_s: int = 3600
    picture_timeout_s: int = 900  # one picture never takes 15 minutes: after that the pod is stuck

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
    # Picture model: "klein4b" (6 GB PC), "qwen" or "qwen_fast" (Qwen-Image-Edit 2511, 24 GB GPU).
    image_model: str = "klein4b"
    qwen_width: int = 1664  # Qwen-Image's own 16:9 size
    qwen_height: int = 928
    qwen_steps: int = 20
    # Sharpen pictures to the video size (1920x1080) with Real-ESRGAN x4plus (BSD-3, 64 MB)
    upscale: bool = True

    # Video model (Wan 2.2 TI2V 5B, Apache 2.0)
    video_workflow: str = "wan22_ti2v_5b"
    video_width: int = 1280
    video_height: int = 704
    video_frames: int = 121  # 121 frames at 24 fps = 5 seconds
    video_fps: int = 24
    video_steps: int = 20
    # Which clip model: "5b" (cheap), "14b" (full quality for every shot, best motion, 24 GB+ GPU),
    # "14b_smart" (14B; full quality for fights, a full-quality motion pass plus a quick finish for calm
    # shots), "14b_fast" (14B 4-step for everything, calmest motion).
    # Can be changed on the Settings page.
    video_model: str = "5b"
    # Wan 2.2 14B makes 16 fps clips. 832x480 is its fast size; with clip_hd on, clips are made at
    # 1280x720 (sharper, about 2 to 3 times slower; fine on a 32 GB GPU).
    video14_width: int = 832
    video14_height: int = 480
    video14_hd_width: int = 1280
    video14_hd_height: int = 720
    clip_hd: bool = True
    # Automatic quality checks: bad pictures/clips are remade by themselves (Settings page)
    auto_check: bool = True
    auto_train: bool = True    # train each approved character's face once on the pod (needs the voice server)
    picture_retries: int = 2   # extra tries for a black/blurry/wrong-face picture
    clip_retries: int = 1      # extra tries for a frozen or black clip (clips are expensive)
    face_takes: int = 3        # versions made of each character's master face; the best is kept, the rest stay to pick from
    extend_clips: bool = True  # long shots get a second clip that continues the motion (about 10 s instead of 5)
    auto_director: bool = True  # one click first lets the director choose framing, camera, pacing and cuts
    auto_lipsync: bool = True  # talking shots get a clip whose mouth follows the voice (after the voices)
    auto_sound: bool = True    # the one-click episode makes scene music, room sound and sound effects
    auto_fix: bool = True      # after a master face is made, repair small flaws (hands, glasses, eyes) without redrawing it
    clip_takes: int = 1        # versions made of every clip; the quality check keeps the best (1 to 3)
    smooth_motion: bool = True # interpolate 16 fps AI clips to smooth 30 fps when editing (CPU, free)
    gpu_price_per_hour: float = 0.74  # for the cost estimate (RunPod RTX PRO 4500)
    face_model_dir: str = "/app/models/faces"
    video14_frames: int = 81  # 81 frames at 16 fps = 5 seconds
    video14_fps: int = 16
    video14_steps: int = 20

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

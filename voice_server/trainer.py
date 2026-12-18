"""Face training on the pod: one small LoRA per character, made with ai-toolkit (MIT, by Ostris).

The app sends a dataset (pictures of the character made from its approved master picture, each
with a caption) and the master picture itself. Training teaches Qwen-Image-Edit 2511 to keep that
exact face, body and outfit when picture 1 is the master, which is how the app makes every shot.

The finished LoRA is copied into ComfyUI's loras folder (on the network volume, so it survives a
Stop/Start) and the app downloads a copy to the PC. A new pod gets it back with PUT /loras/<file>.
"""
from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

TRAIN_DIR = Path(os.environ.get("TRAIN_DIR", "/workspace/face-training"))
AITK_DIR = Path(os.environ.get("AI_TOOLKIT_DIR", "/workspace/voice-server/ai-toolkit"))
AITK_PY = os.environ.get("AI_TOOLKIT_PYTHON", "/workspace/voice-server/venv-train/bin/python")
LORA_DIR = Path(os.environ.get("COMFY_LORA_DIR", "/workspace/runpod-slim/ComfyUI/models/loras"))
BASE_MODEL = os.environ.get("TRAIN_BASE_MODEL", "Qwen/Qwen-Image-Edit-2511")

_NAME = re.compile(r"^[a-z0-9_]{2,60}$")
_procs: dict[str, subprocess.Popen] = {}
_lock = threading.Lock()


# Request bodies live at module level: with "from __future__ import annotations", FastAPI cannot see a
# model class defined inside make_router, treats the body as query parameters and answers 422.
class Sample(BaseModel):
    image_b64: str
    caption: str


class TrainIn(BaseModel):
    name: str                 # file-safe name, e.g. "s1_y18_face"
    trigger: str              # word that stands for the character in captions/prompts
    master_b64: str           # the approved master picture (control image)
    samples: list[Sample]
    steps: int = 1500
    rank: int = 16


class FetchIn(BaseModel):
    folder: str     # ComfyUI models sub-folder, e.g. "checkpoints"
    filename: str
    url: str        # a Hugging Face download link


def make_router(auth, before_training) -> APIRouter:
    r = APIRouter()

    def _job_dir(name: str) -> Path:
        if not _NAME.match(name):
            raise HTTPException(400, "name must be 2-60 of a-z, 0-9 and _")
        return TRAIN_DIR / name

    @r.post("/train")
    def train(body: TrainIn, _: None = Depends(auth)):
        d = _job_dir(body.name)
        with _lock:
            p = _procs.get(body.name)
            if p is not None and p.poll() is None:
                return {"name": body.name, "status": "running"}
            if any(q.poll() is None for q in _procs.values()):
                raise HTTPException(409, "Another face is being trained; try again when it finishes")
            if not Path(AITK_PY).exists():
                raise HTTPException(503, "The trainer is not installed. Run the voice server setup line again.")
            if len(body.samples) < 6:
                raise HTTPException(400, "Need at least 6 pictures to train a face")
            # The first training downloads the full Qwen picture model (about 58 GB) into the cache
            cached = any((Path(os.environ.get("HF_HOME", "/workspace/hf-cache")) / "hub").glob(
                "models--" + BASE_MODEL.replace("/", "--")))
            free = disk_free_gb(TRAIN_DIR.parent) or 0
            need = 10 if cached else 70
            if free < need:
                raise HTTPException(507, f"Not enough room on the pod to train a face: {free:.0f} GB free, about "
                                         f"{need} GB needed (the first training downloads the 58 GB Qwen model). "
                                         "Make the network volume bigger in RunPod Storage, or untick face "
                                         "training in Settings.")
            shutil.rmtree(d, ignore_errors=True)
            (d / "targets").mkdir(parents=True)
            (d / "control").mkdir()
            master = base64.b64decode(body.master_b64)
            for i, s in enumerate(body.samples):
                stem = f"{i:03d}"
                (d / "targets" / f"{stem}.png").write_bytes(base64.b64decode(s.image_b64))
                (d / "targets" / f"{stem}.txt").write_text(s.caption.replace("[trigger]", body.trigger))
                (d / "control" / f"{stem}.png").write_bytes(master)
            cfg = _config(body, d)
            (d / "config.yaml").write_text(cfg)
            before_training()  # unload the voice models and ask ComfyUI to free the GPU
            log = open(d / "train.log", "w")
            _procs[body.name] = subprocess.Popen([AITK_PY, "run.py", str(d / "config.yaml")], cwd=str(AITK_DIR),
                                                 stdout=log, stderr=subprocess.STDOUT)
        return {"name": body.name, "status": "running"}

    @r.get("/train/{name}")
    def status(name: str, _: None = Depends(auth)):
        d = _job_dir(name)
        out = _final_lora(d, name)
        p = _procs.get(name)
        running = p is not None and p.poll() is None
        log = (d / "train.log").read_text(errors="replace") if (d / "train.log").exists() else ""
        steps = re.findall(r"(\d+)/(\d+) \[", log)
        step, total = (int(steps[-1][0]), int(steps[-1][1])) if steps else (0, 0)
        if running:
            state = "running"
        elif out is not None:
            state = "done"
            LORA_DIR.mkdir(parents=True, exist_ok=True)
            target = LORA_DIR / f"{name}.safetensors"
            if not target.exists():
                shutil.copy2(out, target)
        elif p is not None or d.exists():
            state = "failed" if p is not None or log else "unknown"
        else:
            state = "unknown"
        return {"name": name, "status": state, "step": step, "total": total,
                "file": f"{name}.safetensors" if state == "done" else None,
                "log_tail": "\n".join(log.strip().splitlines()[-15:]) if state == "failed" else ""}

    @r.get("/loras")
    def list_loras(_: None = Depends(auth)):
        return sorted(p.name for p in LORA_DIR.glob("*.safetensors")) if LORA_DIR.exists() else []

    @r.get("/loras/{file}")
    def get_lora(file: str, _: None = Depends(auth)):
        p = LORA_DIR / Path(file).name
        if not p.exists():
            raise HTTPException(404, "No such LoRA on this pod")
        return FileResponse(p, media_type="application/octet-stream", filename=p.name)

    @r.put("/loras/{file}")
    async def put_lora(file: str, request: Request, _: None = Depends(auth)):
        name = Path(file).name
        if not name.endswith(".safetensors"):
            raise HTTPException(400, "Only .safetensors files")
        LORA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = LORA_DIR / (name + ".part")
        with open(tmp, "wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
        tmp.replace(LORA_DIR / name)
        return {"ok": True, "file": name}

    @r.post("/models/fetch")
    def fetch_model(body: FetchIn, _: None = Depends(auth)):
        """Download a model file straight onto the pod (the app asks for this once, for music and
        sound models), so nothing big passes through the PC."""
        if body.folder not in _MODEL_FOLDERS:
            raise HTTPException(400, f"folder must be one of {sorted(_MODEL_FOLDERS)}")
        name = Path(body.filename).name
        if not name.endswith(".safetensors") or not body.url.startswith("https://huggingface.co/"):
            raise HTTPException(400, "Only .safetensors files from huggingface.co")
        dest = MODELS_DIR / body.folder / name
        with _lock:
            if dest.exists():
                return {"file": name, "state": "done"}
            t = _fetches.get(name)
            if t is None or not t.is_alive():
                t = threading.Thread(target=_download, args=(body.url, dest), daemon=True)
                _fetches[name] = t
                _fetch_errors.pop(name, None)
                t.start()
        return {"file": name, "state": "downloading"}

    @r.get("/models/fetch/{folder}/{file}")
    def fetch_status(folder: str, file: str, _: None = Depends(auth)):
        name = Path(file).name
        dest = MODELS_DIR / folder / name
        if dest.exists():
            return {"file": name, "state": "done"}
        if name in _fetch_errors:
            return {"file": name, "state": "failed", "error": _fetch_errors[name]}
        part = dest.with_name(name + ".part")
        t = _fetches.get(name)
        state = "downloading" if t is not None and t.is_alive() else "missing"
        return {"file": name, "state": state, "bytes": part.stat().st_size if part.exists() else 0}

    return r


MODELS_DIR = LORA_DIR.parent
_MODEL_FOLDERS = {"checkpoints", "text_encoders", "vae", "diffusion_models", "loras", "audio_encoders"}
_fetches: dict[str, threading.Thread] = {}
_fetch_errors: dict[str, str] = {}


DISK_MARGIN = 5 * 10**9  # always leave 5 GB free for ComfyUI's outputs and temporary files


_used_cache: dict[str, tuple[float, int]] = {}


def _volume_free(p: Path) -> int:
    """Free bytes. A RunPod network volume reports the whole storage cluster (hundreds of TB), not your
    volume, so there the free space is VOLUME_GB (your volume's size, default 160) minus what /workspace uses."""
    import time

    usage = shutil.disk_usage(p)
    if usage.total < 50 * 10**12:  # a normal disk reports its own size
        return usage.free
    root = "/workspace" if str(p).startswith("/workspace") else str(p)
    hit = _used_cache.get(root)
    if hit is None or time.time() - hit[0] > 300:
        out = subprocess.run(["du", "-sb", root], capture_output=True, text=True, timeout=600).stdout
        hit = (time.time(), int(out.split()[0]) if out.strip() else 0)
        _used_cache[root] = hit
    return max(0, int(float(os.environ.get("VOLUME_GB", "160")) * 10**9) - hit[1])


def disk_free_gb(path: Path = MODELS_DIR) -> float | None:
    try:
        p = path
        while not p.exists() and p != p.parent:
            p = p.parent
        return round(_volume_free(p) / 1e9, 1)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _download(url: str, dest: Path) -> None:
    import requests

    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            # Never fill the disk: a full network volume crashes ComfyUI and this server too
            need = int(r.headers.get("Content-Length") or 0) + DISK_MARGIN
            free = _volume_free(dest.parent)
            if need > free:
                raise RuntimeError(
                    f"The pod's disk is too full: {free / 1e9:.0f} GB free, this file needs {need / 1e9:.0f} GB. "
                    "In RunPod open Storage, make the network volume bigger (160 GB), restart the pod, then Retry.")
            with open(part, "wb") as f:
                for chunk in r.iter_content(8 << 20):
                    f.write(chunk)
        part.replace(dest)
    except Exception as e:  # noqa: BLE001
        _fetch_errors[dest.name] = str(e)[:300]
        part.unlink(missing_ok=True)


def _final_lora(d: Path, name: str) -> Path | None:
    out = d / "output" / name / f"{name}.safetensors"
    return out if out.exists() else None


def _config(body, d: Path) -> str:
    # Based on ai-toolkit's Qwen-Image-Edit (plus) 32 GB example: 8-bit transformer, cached text embeddings,
    # 512-768 px buckets. The master picture is the control image of every sample.
    return f"""---
job: extension
config:
  name: "{body.name}"
  process:
    - type: 'diffusion_trainer'
      training_folder: "{d / 'output'}"
      device: cuda:0
      network:
        type: "lora"
        linear: {body.rank}
        linear_alpha: {body.rank}
      save:
        dtype: float16
        save_every: {body.steps}
        max_step_saves_to_keep: 1
      datasets:
        - folder_path: "{d / 'targets'}"
          control_path:
            - "{d / 'control'}"
          caption_ext: "txt"
          caption_dropout_rate: 0.05
          cache_latents_to_disk: true
          resolution: [ 512, 768 ]
      train:
        batch_size: 1
        cache_text_embeddings: true
        steps: {body.steps}
        gradient_accumulation: 1
        timestep_type: "weighted"
        train_unet: true
        train_text_encoder: false
        gradient_checkpointing: true
        noise_scheduler: "flowmatch"
        optimizer: "adamw8bit"
        lr: 1e-4
        disable_sampling: true
        dtype: bf16
      model:
        name_or_path: "{BASE_MODEL}"
        arch: "qwen_image_edit_plus"
        quantize: true
        qtype: "qfloat8"
        quantize_te: true
        qtype_te: "qfloat8"
        low_vram: true
meta:
  name: "[name]"
  version: '1.0'
"""

"""Trained faces: one small LoRA per character, trained once on the GPU pod and kept forever.

1. Make a training set: ~16 pictures of the character built from the approved master picture
   (different angles, expressions, light), each checked automatically.
2. Send it to the pod's trainer (voice server, /train) and wait (about 1 to 2 hours).
3. Download the finished LoRA to this PC (the backup), and remember it on the character.
4. Every time pictures are made, make sure the pod has the LoRA (upload it again from the PC
   backup if this is a new pod) and use it, so the face is the same in every frame.
"""
from __future__ import annotations

import base64
import logging
import time
from pathlib import Path

import requests
from sqlalchemy.orm import Session

from .. import storage
from ..errors import UserFacingError
from ..models import Asset, Character
from .dub import _call, _headers, voice_server
from .quality import check_image
from .sheets import sheet_text

log = logging.getLogger(__name__)

VARIATIONS = [
    "front view, head and shoulders portrait, neutral expression, soft studio light",
    "three-quarter view from the left, upper body, gentle smile, warm window light",
    "three-quarter view from the right, upper body, serious expression, cool evening light",
    "left profile, head and shoulders, calm expression, rim light",
    "right profile, head and shoulders, thoughtful expression, soft daylight",
    "full body standing, front view, relaxed pose, outdoor campus path, daylight",
    "full body walking toward the camera, city street at dusk",
    "sitting at a desk, medium shot, writing in a notebook, lamp light",
    "close-up of the face, laughing, bright morning light",
    "close-up of the face, sad teary eyes, blue night light",
    "close-up of the face, surprised wide eyes, warm light",
    "upper body, arms crossed, confident expression, studio light",
    "medium shot from slightly above, looking up at the camera, soft light",
    "medium shot from slightly below, looking into the distance, dramatic sunset light",
    "back three-quarter view looking over the shoulder, medium shot, soft light",
    "full body side view, running, motion in hair and clothes, daylight",
]
MIN_GOOD = 10


def trigger_for(c: Character) -> str:
    return f"sks{''.join(ch for ch in c.key.lower() if ch.isalnum())}"


def lora_name(c: Character) -> str:
    return f"s{c.project_id}_{''.join(ch for ch in c.key.lower() if ch.isalnum())}_face"


def ready(c: Character) -> bool:
    return bool(c.lora_file) and c.lora_status == "ready"


def build_dataset(db: Session, c: Character, on_tick=None, progress=None) -> list[tuple[Path, str]]:
    from .generate import compose_image_prompt, generate_image

    master = db.get(Asset, c.master_asset_id) if c.master_asset_id else None
    if master is None:
        raise UserFacingError(f"{c.name} has no master picture yet.")
    mpath = storage.abs_path(master.path)
    sheet = sheet_text(c.name, c.sheet)
    good: list[tuple[Path, str]] = []
    for i, v in enumerate(VARIATIONS):
        prompt = compose_image_prompt(
            c.project, f"The exact same person as picture 1, same face, hair, body, outfit and accessories, {v}",
            f"Exact character details: {sheet}" if sheet else "")
        for attempt in range(2):
            rel = generate_image(db, c.project, prompt, [mpath], f"projects/{c.project_id}/faces/{c.key.lower()}",
                                 1000 + i * 31 + attempt * 7919, f"{c.name} training {i + 1}", on_tick,
                                 ref_labels=[c.name])
            path = storage.abs_path(rel)
            qc = check_image(path, [mpath])
            if qc.ok:
                good.append((path, f"[trigger], {c.name}, {v}"))
                break
        if progress:
            progress(0.05 + 0.35 * (i + 1) / len(VARIATIONS), f"Training pictures for {c.name}: {len(good)} good")
    if len(good) < MIN_GOOD:
        raise UserFacingError(f"Only {len(good)} of {len(VARIATIONS)} training pictures of {c.name} passed the checks. "
                              "Try a clearer master picture (face visible, good light), then train again.")
    return good


def _b64(p: Path) -> str:
    return base64.b64encode(p.read_bytes()).decode()


def train(db: Session, c: Character, progress, tick, steps: int = 1500) -> str:
    """The whole thing: pictures -> train on the pod -> download to this PC. Returns the LoRA file name."""
    from .dub import free_comfyui

    if not voice_server(db)[0]:
        raise UserFacingError("Face training runs on the pod's voice server. Put its address on the Settings page.")
    c.lora_status = "training"
    db.commit()
    try:
        samples = build_dataset(db, c, tick, progress)
        master = storage.abs_path(db.get(Asset, c.master_asset_id).path)
        name = lora_name(c)
        free_comfyui(db)
        _call(db, "POST", "/train", timeout=600, json={
            "name": name, "trigger": trigger_for(c), "master_b64": _b64(master), "steps": steps,
            "samples": [{"image_b64": _b64(p), "caption": cap} for p, cap in samples]})
        start = time.time()
        while True:
            st = _call(db, "GET", f"/train/{name}", timeout=60).json()
            if st["status"] == "done":
                break
            if st["status"] in ("failed", "unknown"):
                raise UserFacingError(f"Face training for {c.name} failed on the pod. Last log lines:\n"
                                      f"{st.get('log_tail', '')}")
            frac = st["step"] / st["total"] if st.get("total") else 0.0
            progress(0.4 + 0.55 * frac, f"Training {c.name}'s face on the GPU: step {st['step']}/{st['total'] or steps}")
            if time.time() - start > 6 * 3600:
                raise UserFacingError(f"Face training for {c.name} took more than 6 hours; stopped waiting.")
            if tick:
                tick(time.time() - start, "running")
            time.sleep(30)
        file = st["file"]
        progress(0.96, f"Saving {c.name}'s trained face on this PC")
        rel = download(db, c, file)
        c.lora_file, c.lora_local, c.lora_status = file, rel, "ready"
        db.commit()
        return file
    except Exception:
        db.rollback()
        c = db.get(Character, c.id)
        c.lora_status = "failed"
        db.commit()
        raise


def download(db: Session, c: Character, file: str) -> str:
    url, pw = voice_server(db)
    rel = f"projects/{c.project_id}/faces/{file}"
    out = storage.abs_path(rel)
    out.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(f"{url}/loras/{file}", headers=_headers(pw), stream=True, timeout=1800) as r:
        r.raise_for_status()
        tmp = out.with_suffix(".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        tmp.replace(out)
    return rel


_ON_POD: dict[tuple[str, str], float] = {}


def ensure_on_pod(db: Session, client, chars: list[Character]) -> list[tuple[str, float]]:
    """The trained faces to use for these characters, uploaded again from this PC if the pod lacks them."""
    use = [c for c in chars if ready(c)]
    if not use:
        return []
    try:
        have = set(client.model_files("LoraLoaderModelOnly", "lora_name"))
    except Exception as e:  # noqa: BLE001
        log.warning("Could not list LoRAs on %s: %s", client.base, e)
        return []
    out = []
    for c in use:
        if c.lora_file not in have:
            local = storage.abs_path(c.lora_local) if c.lora_local else None
            if not local or not local.exists() or not voice_server(db)[0]:
                log.warning("Trained face for %s is missing on the pod and on this PC", c.name)
                continue
            url, pw = voice_server(db)
            log.info("Uploading %s's trained face to the pod", c.name)
            with open(local, "rb") as f:
                r = requests.put(f"{url}/loras/{c.lora_file}", data=f, headers=_headers(pw), timeout=1800)
            if not r.ok:
                log.warning("Upload of %s failed: %s %s", c.lora_file, r.status_code, r.text[:200])
                continue
        out.append((c.lora_file, 0.9 if len(use) == 1 else 0.75))
    return out[:3]


_angles_checked: dict[str, bool] = {}


def ensure_angles(db: Session, client) -> bool:
    """True when the pod has the multiple-angles LoRA (for real front/side/back views). If it doesn't,
    this PC downloads it once (Apache 2.0) and uploads it through the voice server, like trained faces."""
    from .backends.workflows import QWEN_ANGLES_FILE as F

    if _angles_checked.get(client.base):
        return True
    try:
        if F.filename in client.model_files(F.node, F.field):
            _angles_checked[client.base] = True
            return True
    except Exception as e:  # noqa: BLE001
        log.warning("Could not list LoRAs on %s: %s", client.base, e)
        return False
    url, pw = voice_server(db)
    if not url:
        return False
    local = storage.abs_path(f"models/{F.filename}")
    try:
        if not local.exists():
            local.parent.mkdir(parents=True, exist_ok=True)
            log.info("Downloading the multiple-angles LoRA to this PC")
            with requests.get(F.url, stream=True, timeout=600) as r:
                r.raise_for_status()
                tmp = local.with_suffix(".part")
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                tmp.replace(local)
        with open(local, "rb") as f:
            r = requests.put(f"{url}/loras/{F.filename}", data=f, headers=_headers(pw), timeout=1800)
        if not r.ok:
            log.warning("Upload of the angles LoRA failed: %s %s", r.status_code, r.text[:200])
            return False
    except Exception as e:  # noqa: BLE001  (views are still asked for in words)
        log.warning("Could not get the angles LoRA onto the pod: %s", e)
        return False
    _angles_checked[client.base] = True
    return True

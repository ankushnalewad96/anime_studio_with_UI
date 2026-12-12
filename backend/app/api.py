"""REST API used by the web UI. Open http://localhost:8000/docs for the full list."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import serialize as ser
from . import storage
from .config import get_settings
from .db import get_db
from .jobs import create_job, run_job
from .models import Asset, Character, Episode, Job, Line, Project, Short, Shot, Speaker
from .runtime import EDITABLE, SECRET, runtime_value, set_runtime_value
from .services import import_pack

router = APIRouter(prefix="/api")

IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_TYPES = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}


def _get(db: Session, model, id_):
    obj = db.get(model, id_)
    if obj is None:
        raise HTTPException(404, f"{model.__name__} {id_} not found")
    return obj


async def _save_upload(f: UploadFile, folder: str, allowed: set[str]) -> str:
    suffix = Path(f.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, f"File type {suffix or '?'} not allowed. Use: {', '.join(sorted(allowed))}")
    data = await f.read()
    if len(data) > 200 * 1024 * 1024:
        raise HTTPException(400, "File is larger than 200 MB")
    return storage.save_bytes(folder, suffix, data)


# ---------------------------------------------------------------------------
# System
# ---------------------------------------------------------------------------
@router.get("/health")
def health():
    return {"ok": True}


@router.get("/system")
def system(db: Session = Depends(get_db)):
    from .pipeline.backends.workflows import WORKFLOW_FILES

    from .pipeline.backends.workflows import UPSCALE_FILE
    from .pipeline.generate import (clip_mode, comfy_client, image_model, image_size, is_low_vram, server_urls,
                                    upscale_size, video_model)

    s = get_settings()
    w, h = image_size(db)
    out = {
        "gen_backend": runtime_value(db, "gen_backend"),
        "comfyui_urls": runtime_value(db, "comfyui_urls"),
        "comfyui_video_urls": runtime_value(db, "comfyui_video_urls") or "",
        "clip_mode": clip_mode(db),
        "low_vram": is_low_vram(db),
        "image_size": f"{w}x{h}",
        "image_workflow": "qwen_edit_2511" if image_model(db).startswith("qwen") and not s.image_workflow.startswith("custom:")
        else s.image_workflow,
        "image_model": image_model(db),
        "upscale": bool(upscale_size(db)),
        "video_workflow": "wan22_i2v_14b" if video_model(db).startswith("14b") and not s.video_workflow.startswith("custom:")
        else s.video_workflow,
        "video_model": video_model(db),
        "tts_backend": s.tts_backend,
        "queue_mode": s.queue_mode,
        "has_password": bool(runtime_value(db, "comfyui_password")),
        "has_video_password": bool(runtime_value(db, "comfyui_video_password")),
        "servers": [],
    }
    if out["gen_backend"] != "comfyui":
        return out
    roles: dict[str, list[str]] = {}
    for u in server_urls(db, "image"):
        roles.setdefault(u, []).append("pictures")
    if out["clip_mode"] == "ai":
        for u in server_urls(db, "video"):
            roles.setdefault(u, []).append("clips")
    wf_for = {"pictures": out["image_workflow"], "clips": out["video_workflow"]}
    for url, used_for in roles.items():
        info: dict = {"url": url, "online": False, "missing_models": [], "used_for": used_for}
        try:
            c = comfy_client(db, url)
            stats = c.system_stats()
            dev = (stats.get("devices") or [{}])[0]
            info.update(online=True, gpu=dev.get("name"), vram_gb=round((dev.get("vram_total") or 0) / 2**30, 1),
                        comfyui_version=stats.get("system", {}).get("comfyui_version"))
            for r in used_for:
                files = list(WORKFLOW_FILES.get(wf_for[r], []))
                if r == "pictures" and out["upscale"]:
                    files.append(UPSCALE_FILE)
                for m in files:
                    if m.filename not in c.model_files(m.node, m.field):
                        info["missing_models"].append({"file": m.filename, "folder": m.folder, "size": m.size})
        except Exception as e:  # noqa: BLE001
            info["error"] = str(e)[:200]
        out["servers"].append(info)
    return out


@router.get("/config")
def config(db: Session = Depends(get_db)):
    """Current settings without contacting any GPU server (fast)."""
    from .pipeline.generate import clip_mode, image_size, is_low_vram

    w, h = image_size(db)
    return {"gen_backend": runtime_value(db, "gen_backend"), "clip_mode": clip_mode(db),
            "low_vram": is_low_vram(db), "image_size": f"{w}x{h}"}


class SettingsIn(BaseModel):
    gen_backend: str | None = None
    comfyui_urls: str | None = None
    comfyui_video_urls: str | None = None
    clip_mode: str | None = None
    low_vram: bool | None = None
    comfyui_password: str | None = None
    comfyui_video_password: str | None = None
    video_model: str | None = None
    image_model: str | None = None
    upscale: bool | None = None


@router.put("/system/settings")
def update_settings(body: SettingsIn, db: Session = Depends(get_db)):
    for k in EDITABLE:
        v = getattr(body, k)
        clearable = k in ("comfyui_video_urls", *SECRET)
        if v is not None or (clearable and k in body.model_fields_set):
            v = "" if v is None else v
            if k == "gen_backend" and v not in ("comfyui", "mock"):
                raise HTTPException(400, "gen_backend must be comfyui or mock")
            if k == "image_model" and v not in ("klein4b", "qwen", "qwen_fast"):
                raise HTTPException(400, "image_model must be klein4b, qwen or qwen_fast")
            if k == "video_model" and v not in ("5b", "14b", "14b_smart", "14b_fast"):
                raise HTTPException(400, "video_model must be 5b, 14b, 14b_smart or 14b_fast")
            if k == "clip_mode" and v not in ("ai", "zoom"):
                raise HTTPException(400, "clip_mode must be ai or zoom")
            set_runtime_value(db, k, v.strip() if isinstance(v, str) else v)
    return {k: (bool(runtime_value(db, k)) if k in SECRET else runtime_value(db, k)) for k in EDITABLE}


@router.get("/voices")
def voices():
    from .pipeline.voice import KOKORO_VOICES

    return KOKORO_VOICES


# ---------------------------------------------------------------------------
# Projects, characters, speakers
# ---------------------------------------------------------------------------
class ProjectIn(BaseModel):
    name: str | None = None
    style_suffix: str | None = None
    video_style: str | None = None


@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    return [ser.project(db, p) for p in db.query(Project).order_by(Project.id)]


@router.post("/projects")
def create_project(body: ProjectIn, db: Session = Depends(get_db)):
    p = Project(name=body.name or "New series", style_suffix=body.style_suffix or "", video_style=body.video_style or "")
    db.add(p)
    db.commit()
    return ser.project(db, p)


@router.get("/projects/{pid}")
def get_project(pid: int, db: Session = Depends(get_db)):
    return ser.project(db, _get(db, Project, pid))


@router.patch("/projects/{pid}")
def update_project(pid: int, body: ProjectIn, db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(p, k, v)
    db.commit()
    return ser.project(db, p)


@router.post("/projects/{pid}/import")
async def import_production_pack(pid: int, file: UploadFile | None = File(None), text: str | None = Form(None),
                                 db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    if file is not None:
        text = (await file.read()).decode("utf-8", errors="replace")
    if not text:
        raise HTTPException(400, "Send the production pack as a file or as text")
    try:
        ep = import_pack(db, p, text)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"episode_id": ep.id, "shots": len(ep.shots), "lines": len(ep.lines)}


class CharacterIn(BaseModel):
    key: str | None = None
    name: str | None = None
    description: str | None = None
    aliases: list[str] | None = None


@router.post("/projects/{pid}/characters")
def add_character(pid: int, body: CharacterIn, db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    if not body.key or not body.name:
        raise HTTPException(400, "key and name are required")
    c = Character(project_id=p.id, key=body.key.upper(), name=body.name, description=body.description or "",
                  aliases=body.aliases or [body.name])
    db.add(c)
    db.commit()
    return ser.character(db, c)


@router.patch("/characters/{cid}")
def update_character(cid: int, body: CharacterIn, db: Session = Depends(get_db)):
    c = _get(db, Character, cid)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(c, k, v.upper() if k == "key" else v)
    db.commit()
    return ser.character(db, c)


@router.delete("/characters/{cid}")
def delete_character(cid: int, db: Session = Depends(get_db)):
    db.delete(_get(db, Character, cid))
    db.commit()
    return {"ok": True}


@router.post("/characters/{cid}/master")
async def upload_master(cid: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    c = _get(db, Character, cid)
    rel = await _save_upload(file, f"projects/{c.project_id}/characters", IMAGE_TYPES)
    a = Asset(project_id=c.project_id, kind="master", path=rel, meta={"character_id": c.id, "uploaded": True, "backend": "upload"})
    db.add(a)
    db.flush()
    c.master_asset_id = a.id
    db.commit()
    return ser.character(db, c)


@router.get("/characters/{cid}/masters")
def list_masters(cid: int, db: Session = Depends(get_db)):
    c = _get(db, Character, cid)
    rows = db.query(Asset).filter(Asset.kind == "master", Asset.project_id == c.project_id).order_by(Asset.id.desc())
    return [ser.asset(a) for a in rows if (a.meta or {}).get("character_id") == c.id]


class PickIn(BaseModel):
    asset_id: int


@router.put("/characters/{cid}/master")
def pick_master(cid: int, body: PickIn, db: Session = Depends(get_db)):
    c = _get(db, Character, cid)
    _get(db, Asset, body.asset_id)
    c.master_asset_id = body.asset_id
    db.commit()
    return ser.character(db, c)


class SeedIn(BaseModel):
    seed: int | None = None
    count: int | None = None


@router.post("/characters/{cid}/generate-master")
def generate_master(cid: int, body: SeedIn | None = None, db: Session = Depends(get_db)):
    c = _get(db, Character, cid)
    j = create_job(db, "character_master", {"character_id": c.id, "seed": body.seed if body else None},
                   project_id=c.project_id)
    return ser.job(j)


class SpeakerIn(BaseModel):
    name: str | None = None
    voice: str | None = None
    speed: float | None = None


@router.post("/projects/{pid}/speakers")
def add_speaker(pid: int, body: SpeakerIn, db: Session = Depends(get_db)):
    _get(db, Project, pid)
    s = Speaker(project_id=pid, name=body.name or "Narrator", voice=body.voice or "am_michael", speed=body.speed or 1.0)
    db.add(s)
    db.commit()
    return ser.speaker(s)


@router.patch("/speakers/{sid}")
def update_speaker(sid: int, body: SpeakerIn, db: Session = Depends(get_db)):
    s = _get(db, Speaker, sid)
    changed = body.model_dump(exclude_none=True)
    for k, v in changed.items():
        setattr(s, k, v)
    if "voice" in changed or "speed" in changed:  # old recordings no longer match
        for ep in s.project.episodes:
            for ln in ep.lines:
                if ln.speaker == s.name:
                    ln.audio_asset_id, ln.duration, ln.words = None, 0.0, []
    db.commit()
    return ser.speaker(s)


class PreviewIn(BaseModel):
    text: str = "At thirty years old, I died on the last train home."


@router.post("/speakers/{sid}/preview")
def preview_voice(sid: int, body: PreviewIn, db: Session = Depends(get_db)):
    from .pipeline.voice import synthesize

    s = _get(db, Speaker, sid)
    rel, out = storage.new_path("previews", ".wav")
    synthesize(body.text[:300], s.voice, s.speed, out)
    return {"url": storage.url(rel)}


# ---------------------------------------------------------------------------
# Episodes, shots, lines
# ---------------------------------------------------------------------------
@router.get("/episodes/{eid}")
def get_episode(eid: int, db: Session = Depends(get_db)):
    return ser.episode(db, _get(db, Episode, eid))


@router.delete("/episodes/{eid}")
def delete_episode(eid: int, db: Session = Depends(get_db)):
    db.delete(_get(db, Episode, eid))
    db.commit()
    return {"ok": True}


@router.post("/episodes/{eid}/music")
async def upload_music(eid: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    e = _get(db, Episode, eid)
    rel = await _save_upload(file, f"projects/{e.project_id}/music", AUDIO_TYPES)
    a = Asset(project_id=e.project_id, kind="music", path=rel)
    db.add(a)
    db.flush()
    e.music_asset_id = a.id
    db.commit()
    return {"music_url": storage.url(rel)}


class ShotIn(BaseModel):
    quote: str | None = None
    prompt: str | None = None
    refs: list[str] | None = None
    animate: bool | None = None
    motion_prompt: str | None = None
    memory: bool | None = None
    overlay_text: str | None = None
    min_duration: float | None = None
    selected_images: list[int] | None = None
    video_asset_id: int | None = None
    action: bool | None = None  # send null to go back to "decide from the words"
    end_prompt: str | None = None


@router.patch("/shots/{sid}")
def update_shot(sid: int, body: ShotIn, db: Session = Depends(get_db)):
    s = _get(db, Shot, sid)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(s, k, v)
    db.commit()
    return ser.shot(db, s)


@router.get("/shots/{sid}/assets")
def shot_assets(sid: int, db: Session = Depends(get_db)):
    _get(db, Shot, sid)
    return [ser.asset(a) for a in db.query(Asset).filter(Asset.shot_id == sid).order_by(Asset.id.desc())]


@router.post("/shots/{sid}/images")
def make_images(sid: int, body: SeedIn | None = None, db: Session = Depends(get_db)):
    s = _get(db, Shot, sid)
    # "New pictures" shows the new ones right away; older ones stay under "Edit".
    params = {"shot_id": s.id, "count": (body.count if body and body.count else 2),
              "seed": body.seed if body else None, "replace": True}
    return ser.job(create_job(db, "shot_images", params, project_id=s.episode.project_id, episode_id=s.episode_id,
                              shot_id=s.id))


@router.post("/shots/{sid}/clip")
def make_clip(sid: int, body: SeedIn | None = None, db: Session = Depends(get_db)):
    s = _get(db, Shot, sid)
    return ser.job(create_job(db, "shot_clip", {"shot_id": s.id, "seed": body.seed if body else None},
                              project_id=s.episode.project_id, episode_id=s.episode_id, shot_id=s.id))


@router.post("/shots/{sid}/upload")
async def upload_shot_image(sid: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Use your own picture (for example one you made in Gemini) for this shot."""
    s = _get(db, Shot, sid)
    ep = s.episode
    suffix = Path(file.filename or "").suffix.lower()
    kind = "video" if suffix in (".mp4", ".mov", ".webm") else "image"
    rel = await _save_upload(file, f"projects/{ep.project_id}/ep{ep.number}/uploads",
                             IMAGE_TYPES | {".mp4", ".mov", ".webm"})
    a = Asset(project_id=ep.project_id, kind=kind, path=rel, shot_id=s.id, meta={"uploaded": True, "backend": "upload"})
    db.add(a)
    db.flush()
    if kind == "video":
        s.video_asset_id = a.id
    else:
        s.selected_images = (s.selected_images or [])[:1] + [a.id] if s.selected_images else [a.id]
    db.commit()
    return ser.shot(db, s)


class LineIn(BaseModel):
    text: str | None = None
    speaker: str | None = None


@router.patch("/lines/{lid}")
def update_line(lid: int, body: LineIn, db: Session = Depends(get_db)):
    ln = _get(db, Line, lid)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(ln, k, v)
    ln.audio_asset_id, ln.duration, ln.words = None, 0.0, []
    db.commit()
    return ser.line(db, ln)


class RangeIn(BaseModel):
    shot_from: int | None = None
    shot_to: int | None = None
    shot_numbers: list[int] | None = None
    redo: bool = False
    redo_images: bool = False  # replace pictures that already exist (e.g. test-mode placeholders)
    animate: bool = True


def _numbers(ep: Episode, body: RangeIn | None) -> list[int]:
    all_nums = [s.number for s in ep.shots]
    if body and body.shot_numbers:
        return [n for n in body.shot_numbers if n in all_nums]
    lo = body.shot_from if body and body.shot_from else min(all_nums)
    hi = body.shot_to if body and body.shot_to else max(all_nums)
    nums = [n for n in all_nums if lo <= n <= hi]
    if not nums:
        raise HTTPException(400, "No shots in that range")
    return nums


@router.post("/episodes/{eid}/voices")
def make_voices(eid: int, body: RangeIn | None = None, db: Session = Depends(get_db)):
    ep = _get(db, Episode, eid)
    return ser.job(create_job(db, "voices", {"episode_id": ep.id, "shot_numbers": _numbers(ep, body),
                                             "redo": bool(body and body.redo)},
                              project_id=ep.project_id, episode_id=ep.id))


@router.post("/episodes/{eid}/render")
def render_episode(eid: int, body: RangeIn | None = None, db: Session = Depends(get_db)):
    ep = _get(db, Episode, eid)
    return ser.job(create_job(db, "render_episode", {"episode_id": ep.id, "shot_numbers": _numbers(ep, body)},
                              project_id=ep.project_id, episode_id=ep.id))


@router.post("/episodes/{eid}/produce")
def produce(eid: int, body: RangeIn | None = None, db: Session = Depends(get_db)):
    """One click: pictures -> clips -> voices -> final video for a range of shots."""
    ep = _get(db, Episode, eid)
    return ser.job(create_job(db, "produce", {"episode_id": ep.id, "shot_numbers": _numbers(ep, body),
                                              "animate": body.animate if body else True,
                                              "redo_images": bool(body and body.redo_images)},
                              project_id=ep.project_id, episode_id=ep.id))


class ShortIn(BaseModel):
    title: str | None = None
    shot_numbers: list[int] | None = None
    end_text: str | None = None


@router.post("/episodes/{eid}/shorts")
def add_short(eid: int, body: ShortIn, db: Session = Depends(get_db)):
    ep = _get(db, Episode, eid)
    s = Short(episode_id=ep.id, title=body.title or "New Short", shot_numbers=body.shot_numbers or [],
              end_text=body.end_text or "")
    db.add(s)
    db.commit()
    return ser.short(s)


@router.patch("/shorts/{sid}")
def update_short(sid: int, body: ShortIn, db: Session = Depends(get_db)):
    s = _get(db, Short, sid)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(s, k, v)
    db.commit()
    return ser.short(s)


@router.post("/shorts/{sid}/render")
def render_short(sid: int, db: Session = Depends(get_db)):
    s = _get(db, Short, sid)
    ep = s.episode
    if not s.shot_numbers:
        raise HTTPException(400, "This Short has no shots")
    # make any missing voices first, then render
    v = create_job(db, "voices", {"episode_id": ep.id, "shot_numbers": s.shot_numbers},
                   project_id=ep.project_id, episode_id=ep.id)
    return ser.job(create_job(db, "render_short", {"short_id": s.id}, project_id=ep.project_id, episode_id=ep.id,
                              depends_on=[v.id]))


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------
@router.get("/jobs")
def list_jobs(episode_id: int | None = None, status: str | None = None, limit: int = 50,
              db: Session = Depends(get_db)):
    q = db.query(Job)
    if episode_id:
        q = q.filter(Job.episode_id == episode_id)
    if status:
        q = q.filter(Job.status == status)
    return [ser.job(j) for j in q.order_by(Job.created_at.desc()).limit(min(limit, 500))]


@router.get("/jobs/{jid}")
def get_job(jid: str, db: Session = Depends(get_db)):
    return ser.job(_get(db, Job, jid))


@router.post("/jobs/{jid}/retry")
def retry_job(jid: str, db: Session = Depends(get_db)):
    j = _get(db, Job, jid)
    if j.status not in ("failed", "done"):
        raise HTTPException(400, "Only finished or failed jobs can be retried")
    new = create_job(db, j.type, j.params, project_id=j.project_id, episode_id=j.episode_id, shot_id=j.shot_id)
    return ser.job(new)


__all__ = ["router", "run_job"]

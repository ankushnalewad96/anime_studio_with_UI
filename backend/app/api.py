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
from .jobs import cancel_jobs, create_job, run_job
from .pipeline.looks import LOOKS
from .models import Asset, Character, Episode, Job, Line, Location, Project, Short, Shot, Speaker
from .runtime import EDITABLE, SECRET, runtime_value, set_runtime_value
from .errors import UserFacingError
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


# Shown on the Settings page, so we can see at a glance that an update really reached the app
APP_VERSION = "2026-12-18 own-sheet-pictures"


@router.get("/system")
def system(db: Session = Depends(get_db)):
    from .pipeline.backends.workflows import WORKFLOW_FILES

    from .pipeline.backends.workflows import UPSCALE_FILE
    from .pipeline.generate import (clip_mode, comfy_client, image_model, image_size, is_low_vram, server_urls,
                                    upscale_size, video_model, clip_hd, _truthy)
    from .pipeline.quality import face_models_ready

    s = get_settings()
    w, h = image_size(db)
    out = {
        "app_version": APP_VERSION,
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
        "clip_hd": clip_hd(db),
        "auto_check": _truthy(runtime_value(db, "auto_check")),
        "auto_train": _truthy(runtime_value(db, "auto_train")),
        "clip_takes": int(runtime_value(db, "clip_takes") or 1),
        "face_takes": int(runtime_value(db, "face_takes") or 1),
        "auto_fix": _truthy(runtime_value(db, "auto_fix")),
        "auto_sound": _truthy(runtime_value(db, "auto_sound")),
        "auto_lipsync": _truthy(runtime_value(db, "auto_lipsync")),
        "auto_director": _truthy(runtime_value(db, "auto_director")),
        "extend_clips": _truthy(runtime_value(db, "extend_clips")),
        "smooth_motion": _truthy(runtime_value(db, "smooth_motion")),
        "gpu_price_per_hour": float(runtime_value(db, "gpu_price_per_hour") or 0),
        "face_check": face_models_ready(),
        "tts_backend": s.tts_backend,
        "queue_mode": s.queue_mode,
        "has_password": bool(runtime_value(db, "comfyui_password")),
        "voice_url": runtime_value(db, "voice_url") or "",
        "has_voice_password": bool(runtime_value(db, "voice_password")),
        "voice_server": _voice_status(db),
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


def _voice_status(db: Session) -> dict:
    from .pipeline.dub import health

    if not runtime_value(db, "voice_url"):
        return {"online": False, "error": "not set: English voices use Kokoro on your PC"}
    try:
        return {"online": True, **health(db)}
    except Exception as e:  # noqa: BLE001
        return {"online": False, "error": str(e)[:200]}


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
    clip_hd: bool | None = None
    auto_check: bool | None = None
    auto_train: bool | None = None
    clip_takes: int | None = None
    face_takes: int | None = None
    auto_fix: bool | None = None
    auto_sound: bool | None = None
    auto_lipsync: bool | None = None
    auto_director: bool | None = None
    extend_clips: bool | None = None
    smooth_motion: bool | None = None
    gpu_price_per_hour: float | None = None
    voice_url: str | None = None
    voice_password: str | None = None


def _saved_settings(db: Session) -> dict:
    return {k: (bool(runtime_value(db, k)) if k in SECRET else runtime_value(db, k)) for k in EDITABLE}


@router.get("/system/settings")
def get_saved_settings(db: Session = Depends(get_db)):
    """Your saved settings only (instant: nothing is checked), so the Settings page can show them at once."""
    return _saved_settings(db)


@router.put("/system/settings")
def update_settings(body: SettingsIn, db: Session = Depends(get_db)):
    for k in EDITABLE:
        v = getattr(body, k)
        clearable = k in ("comfyui_video_urls", "voice_url", *SECRET)
        if v is not None or (clearable and k in body.model_fields_set):
            v = "" if v is None else v
            if k == "gen_backend" and v not in ("comfyui", "mock"):
                raise HTTPException(400, "gen_backend must be comfyui or mock")
            if k == "image_model" and v not in ("klein4b", "qwen", "qwen_fast"):
                raise HTTPException(400, "image_model must be klein4b, qwen or qwen_fast")
            if k == "video_model" and v not in ("5b", "14b", "14b_smart", "14b_fast"):
                raise HTTPException(400, "video_model must be 5b, 14b, 14b_smart or 14b_fast")
            if k == "clip_takes" and v not in (1, 2, 3):
                raise HTTPException(400, "clip_takes must be 1, 2 or 3")
            if k == "face_takes" and v not in (1, 2, 3, 4):
                raise HTTPException(400, "face_takes must be 1 to 4")
            if k == "clip_mode" and v not in ("ai", "zoom"):
                raise HTTPException(400, "clip_mode must be ai or zoom")
            set_runtime_value(db, k, v.strip() if isinstance(v, str) else v)
    return _saved_settings(db)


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
    look: str | None = None
    languages: list[str] | None = None  # dub languages, e.g. ["zh", "hi"]


@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    return [ser.project(db, p) for p in db.query(Project).order_by(Project.id)]


@router.post("/projects")
def create_project(body: ProjectIn, db: Session = Depends(get_db)):
    p = Project(name=body.name or "New series", style_suffix=body.style_suffix or "", video_style=body.video_style or "")
    db.add(p)
    db.commit()
    return ser.project(db, p)


@router.get("/looks")
def looks():
    return [{"key": k, "name": v["name"]} for k, v in LOOKS.items()]


@router.get("/projects/{pid}")
def get_project(pid: int, db: Session = Depends(get_db)):
    from .pipeline.sheets import fill_missing

    p = _get(db, Project, pid)
    from .pipeline.locations import fill_locations

    changed = fill_missing(p.characters)  # every character always has its full detail sheet
    if fill_locations(db, p) or changed:  # and every shot its place
        db.commit()
    return ser.project(db, p)


@router.patch("/projects/{pid}")
def update_project(pid: int, body: ProjectIn, db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "languages":
            v = [_lang(x) for x in v if x != "en"]
        if k == "look" and v and v not in LOOKS:
            raise HTTPException(400, f"look must be one of: {', '.join(LOOKS)} (or empty)")
        if k == "look" and v and v != p.look:
            # A new look: fill each character's detail sheet (only empty fields) and ask for new faces
            from .pipeline.sheets import suggested_sheet

            for c in p.characters:
                sug = suggested_sheet(c.key)
                if sug:
                    c.sheet = {**sug, **{a: b for a, b in (c.sheet or {}).items() if str(b).strip()}}
                c.approved = False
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
    approved: bool | None = None
    sheet: dict[str, str] | None = None


@router.get("/camera-moves")
def camera_moves():
    from .pipeline.generate import CAMERA_MOVES

    return [{"key": k, "text": v} for k, v in CAMERA_MOVES.items()]


@router.get("/sheet-fields")
def sheet_fields():
    from .pipeline.sheets import FIELDS

    return [{"key": k, "label": label, "hint": hint} for k, label, hint in FIELDS]


@router.post("/characters/{cid}/suggest-sheet")
def suggest_sheet(cid: int, db: Session = Depends(get_db)):
    """Fill the sheet with the details written for this series (only empty fields are filled)."""
    from .pipeline.sheets import suggested_sheet

    c = _get(db, Character, cid)
    sug = suggested_sheet(c.key)
    if not sug:
        raise HTTPException(404, f"No suggested sheet for {c.name}; fill the fields yourself.")
    c.sheet = {**sug, **{k: v for k, v in (c.sheet or {}).items() if str(v).strip()}}
    c.approved = False
    db.commit()
    return ser.character(db, c)


@router.post("/characters/{cid}/train-face")
def train_face(cid: int, db: Session = Depends(get_db)):
    c = _get(db, Character, cid)
    if not c.master_asset_id or not c.approved:
        raise HTTPException(400, "Approve this character's face first")
    return ser.job(create_job(db, "train_face", {"character_id": c.id, "redo": True}, project_id=c.project_id))


@router.post("/characters/{cid}/expressions")
def make_expressions(cid: int, db: Session = Depends(get_db)):
    c = _get(db, Character, cid)
    if not c.master_asset_id:
        raise HTTPException(400, "Make or upload the master picture first")
    return ser.job(create_job(db, "character_expressions", {"character_id": c.id}, project_id=c.project_id))


@router.post("/characters/{cid}/turnaround")
def make_turnaround(cid: int, db: Session = Depends(get_db)):
    c = _get(db, Character, cid)
    if not c.master_asset_id:
        raise HTTPException(400, "Make or upload the master picture first")
    return ser.job(create_job(db, "character_turnaround", {"character_id": c.id}, project_id=c.project_id))


class LocationIn(BaseModel):
    key: str | None = None
    name: str | None = None
    description: str | None = None
    ambience: str | None = None


@router.post("/projects/{pid}/locations")
def add_location(pid: int, body: LocationIn, db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    key = (body.key or body.name or "").strip().upper().replace(" ", "_")[:50]
    if not key or not (body.name or "").strip():
        raise HTTPException(400, "A location needs a name")
    if any(loc.key == key for loc in p.locations):
        raise HTTPException(400, f"There is already a location called {key}")
    loc = Location(key=key, name=body.name.strip(), description=(body.description or "").strip())
    p.locations.append(loc)
    db.commit()
    return ser.location(db, loc)


@router.patch("/locations/{lid}")
def update_location(lid: int, body: LocationIn, db: Session = Depends(get_db)):
    loc = _get(db, Location, lid)
    if body.name is not None and body.name.strip():
        loc.name = body.name.strip()
    if body.description is not None and body.description.strip() != loc.description:
        loc.description = body.description.strip()
        loc.plate_asset_id = None  # a new look needs a new picture
    if body.ambience is not None and body.ambience.strip() != (loc.ambience or ""):
        loc.ambience = body.ambience.strip()
        loc.ambience_asset_id = None  # a new sound needs a new recording
    db.commit()
    return ser.location(db, loc)


@router.post("/locations/{lid}/ambience")
def make_ambience(lid: int, db: Session = Depends(get_db)):
    loc = _get(db, Location, lid)
    return ser.job(create_job(db, "location_ambience", {"location_id": loc.id}, project_id=loc.project_id))


def _sound_plan(db: Session, ep: Episode) -> dict:
    from .pipeline.sound import fill_music_plan, scene_seconds, scenes

    if fill_music_plan(ep):
        db.commit()
    out = []
    for n, shots in scenes(ep).items():
        v = (ep.music_plan or {}).get(str(n), {})
        out.append({"scene": n, "title": shots[0].scene_title, "mood": v.get("mood", ""),
                    "seconds": round(scene_seconds(ep, n)), "url": ser._asset_url(db, v.get("asset_id"))})
    sfx = [{"id": ln.id, "shot": ln.shot_number, "text": ln.text, "url": ser._asset_url(db, ln.audio_asset_id)}
           for ln in ep.lines if ln.kind == "sfx"]
    return {"scenes": out, "sfx": sfx}


@router.get("/episodes/{eid}/sound")
def get_sound(eid: int, db: Session = Depends(get_db)):
    return _sound_plan(db, _get(db, Episode, eid))


class MusicIn(BaseModel):
    scene: int
    mood: str


@router.patch("/episodes/{eid}/music")
def set_music_mood(eid: int, body: MusicIn, db: Session = Depends(get_db)):
    ep = _get(db, Episode, eid)
    plan = dict(ep.music_plan or {})
    if str(body.scene) not in plan:
        raise HTTPException(404, "No such scene")
    plan[str(body.scene)] = {"mood": body.mood.strip() or plan[str(body.scene)]["mood"]}  # new mood, new track
    ep.music_plan = plan
    db.commit()
    return _sound_plan(db, ep)


@router.post("/episodes/{eid}/sound")
def make_sound(eid: int, redo: bool = False, db: Session = Depends(get_db)):
    ep = _get(db, Episode, eid)
    return ser.job(create_job(db, "sound", {"episode_id": ep.id, "redo": redo}, project_id=ep.project_id,
                              episode_id=ep.id))


@router.post("/episodes/{eid}/scenes/{scene}/music")
def make_scene_music(eid: int, scene: int, db: Session = Depends(get_db)):
    ep = _get(db, Episode, eid)
    return ser.job(create_job(db, "scene_music", {"episode_id": ep.id, "scene": scene}, project_id=ep.project_id,
                              episode_id=ep.id))


# ---------------------------------------------------------------------------
# Director pass: framing, camera, pacing and cuts for every shot (instant, no GPU)
# ---------------------------------------------------------------------------
@router.get("/episodes/{eid}/director")
def get_director(eid: int, db: Session = Depends(get_db)):
    from .pipeline.director import plan_episode

    ep = _get(db, Episode, eid)
    return {"directed": bool(ep.directed), "shots": [p.as_dict() for p in plan_episode(ep)]}


class DirectorChoice(BaseModel):
    shot_id: int
    framing: str | None = None
    camera: str | None = None
    hold: float | None = None
    transition: str | None = None


class DirectorIn(BaseModel):
    shots: list[DirectorChoice] | None = None  # leave out to accept every suggestion


@router.post("/episodes/{eid}/director")
def apply_director(eid: int, body: DirectorIn, db: Session = Depends(get_db)):
    from .pipeline.director import FRAMINGS, apply_plan, plan_episode
    from .pipeline.generate import CAMERA_MOVES

    ep = _get(db, Episode, eid)
    if body.shots is None:
        choices = [p.as_dict() for p in plan_episode(ep)]
    else:
        choices = [c.model_dump(exclude_none=True) for c in body.shots]
        for c in choices:
            if c.get("framing") and c["framing"] not in FRAMINGS:
                raise HTTPException(400, f"framing must be one of: {', '.join(FRAMINGS)}")
            if c.get("camera") and c["camera"] not in CAMERA_MOVES:
                raise HTTPException(400, f"camera must be one of: {', '.join(CAMERA_MOVES)}")
            if c.get("transition") and c["transition"] not in ("cut", "fade"):
                raise HTTPException(400, "transition must be cut or fade")
    changed = apply_plan(ep, choices)
    db.commit()
    return {"changed": changed, "directed": True, "shots": [p.as_dict() for p in plan_episode(ep)]}


@router.post("/locations/{lid}/plate")
def make_plate(lid: int, db: Session = Depends(get_db)):
    loc = _get(db, Location, lid)
    return ser.job(create_job(db, "location_plate", {"location_id": loc.id}, project_id=loc.project_id))


@router.post("/projects/{pid}/plates")
def make_all_plates(pid: int, redo: bool = False, db: Session = Depends(get_db)):
    """Place pictures for every location: missing or old ones (or all of them with redo)."""
    from .pipeline.generate import plate_is_old

    p = _get(db, Project, pid)
    jobs = [create_job(db, "location_plate", {"location_id": loc.id}, project_id=p.id)
            for loc in p.locations if redo or plate_is_old(db, loc)]
    return [ser.job(x) for x in jobs]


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
        if k in ("sheet", "description") and v != getattr(c, k):
            c.approved = False  # the look changed: check the face again
        if k == "approved" and v and c.master_asset_id:
            # Remember this face: making the character again later keeps this exact face
            a = db.get(Asset, c.master_asset_id)
            if a:
                a.meta = {**(a.meta or {}), "approved": True}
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
    c.master_asset_id, c.approved, c.lora_status = a.id, False, ""  # new face: train again
    db.commit()
    return ser.character(db, c)


@router.post("/characters/{cid}/sheet-picture")
async def upload_sheet_picture(cid: int, sheet: str, slot: str, file: UploadFile = File(...),
                               db: Session = Depends(get_db)):
    """Your own picture for one view (Front, Side, Back, Face) or one expression of this character."""
    from .pipeline.generate import put_sheet_picture

    c = _get(db, Character, cid)
    rel = await _save_upload(file, f"projects/{c.project_id}/characters/cells", IMAGE_TYPES)
    try:
        put_sheet_picture(db, c, sheet, slot, rel)
    except UserFacingError as e:
        raise HTTPException(400, str(e))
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
    c.master_asset_id, c.approved, c.lora_status = body.asset_id, False, ""
    db.commit()
    return ser.character(db, c)


class SeedIn(BaseModel):
    seed: int | None = None
    count: int | None = None
    new_face: bool = False  # True: invent a brand-new face instead of keeping the approved one


@router.post("/characters/{cid}/generate-master")
def generate_master(cid: int, body: SeedIn | None = None, db: Session = Depends(get_db)):
    c = _get(db, Character, cid)
    j = create_job(db, "character_master", {"character_id": c.id, "seed": body.seed if body else None,
                                            "new_face": bool(body and body.new_face)}, project_id=c.project_id)
    return ser.job(j)


class SpeakerIn(BaseModel):
    name: str | None = None
    voice: str | None = None
    speed: float | None = None
    gender: str | None = None
    voices: dict | None = None  # {"hi": {"speaker": "Rohit"}, ...}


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
    if "voice" in changed or "speed" in changed or "gender" in changed or "voices" in changed:
        # old recordings no longer match: forget them so 'Make voices' records them again
        changed_langs = None if "voice" in changed or "speed" in changed or "gender" in changed \
            else set((body.voices or {}).keys())
        for ep in s.project.episodes:
            for ln in ep.lines:
                if ln.speaker != s.name:
                    continue
                if changed_langs is None or "en" in changed_langs:
                    ln.audio_asset_id, ln.duration, ln.words = None, 0.0, []
                for d in ln.dubs:
                    if changed_langs is None or d.lang in changed_langs:
                        d.audio_asset_id, d.duration = None, 0.0
    db.commit()
    return ser.speaker(s)


class PreviewIn(BaseModel):
    text: str = ""
    lang: str = "en"
    emotion: str = ""


PREVIEW_TEXT = {
    "en": "At thirty years old, I died on the last train home.",
    "zh": "三十岁那年，我死在了回家的末班车上。",
    "hi": "तीस साल की उम्र में, मैं घर जाने वाली आखिरी ट्रेन में मर गया।",
    "ta": "முப்பது வயதில், வீட்டுக்குப் போகும் கடைசி ரயிலில் நான் இறந்தேன்.",
    "te": "ముప్పై ఏళ్ల వయసులో, ఇంటికి వెళ్ళే చివరి రైలులో నేను చనిపోయాను.",
    "bn": "তিরিশ বছর বয়সে, বাড়ি ফেরার শেষ ট্রেনে আমি মারা গেলাম।",
}


@router.post("/speakers/{sid}/preview")
def preview_voice(sid: int, body: PreviewIn, db: Session = Depends(get_db)):
    from .pipeline.voice import synthesize_line

    s = _get(db, Speaker, sid)
    rel, out = storage.new_path("previews", ".wav")
    text = (body.text or PREVIEW_TEXT.get(body.lang, PREVIEW_TEXT["en"]))[:300]
    synthesize_line(db, text, body.lang, s, s.name, body.emotion, out)
    return {"url": storage.url(rel)}


@router.get("/voice-options")
def voice_options():
    from .pipeline.dub import INDIC_SPEAKERS, LANGUAGES, QWEN_SPEAKERS
    from .pipeline.voice import KOKORO_VOICES

    return {"languages": {k: v[0] for k, v in LANGUAGES.items()},
            "engines": {k: v[1] for k, v in LANGUAGES.items()},
            "qwen": QWEN_SPEAKERS, "indic": INDIC_SPEAKERS, "kokoro": KOKORO_VOICES}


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
    location: str | None = None  # a location key, or "" for no fixed place
    camera: str | None = None  # a camera move, or "" for automatic
    transition: str | None = None  # "cut" or "fade" (into this shot)


@router.patch("/shots/{sid}")
def update_shot(sid: int, body: ShotIn, db: Session = Depends(get_db)):
    s = _get(db, Shot, sid)
    for k, v in body.model_dump(exclude_unset=True).items():
        if k == "camera":
            from .pipeline.generate import CAMERA_MOVES

            v = (v or "").strip()
            if v and v not in CAMERA_MOVES:
                raise HTTPException(400, f"camera must be one of: {', '.join(CAMERA_MOVES)} (or empty)")
        if k == "transition":
            v = (v or "").strip()
            if v not in ("", "cut", "fade"):
                raise HTTPException(400, "transition must be cut or fade")
        if k == "location":
            v = (v or "").strip().upper() or "-"
            known = {loc.key for loc in s.episode.project.locations}
            if v != "-" and v not in known:
                raise HTTPException(400, f"location must be one of: {', '.join(sorted(known))} (or empty)")
        setattr(s, k, v)
    db.commit()
    return ser.shot(db, s)


@router.post("/shots/{sid}/lipsync")
def make_lipsync(sid: int, db: Session = Depends(get_db)):
    s = _get(db, Shot, sid)
    return ser.job(create_job(db, "lipsync", {"shot_id": s.id}, project_id=s.episode.project_id,
                              episode_id=s.episode_id, shot_id=s.id))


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
    dubs: bool = True  # also make the dubbed versions (the series' languages) when a voice server is set
    lang: str = "en"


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
                                             "redo": bool(body and body.redo), "lang": body.lang if body else "en"},
                              project_id=ep.project_id, episode_id=ep.id))


@router.post("/episodes/{eid}/render")
def render_episode(eid: int, body: RangeIn | None = None, db: Session = Depends(get_db)):
    ep = _get(db, Episode, eid)
    return ser.job(create_job(db, "render_episode", {"episode_id": ep.id, "shot_numbers": _numbers(ep, body),
                                                     "lang": body.lang if body else "en"},
                              project_id=ep.project_id, episode_id=ep.id))


def _lang(code: str) -> str:
    from .pipeline.dub import LANGUAGES

    if code not in LANGUAGES:
        raise HTTPException(400, f"Unknown language {code}. Choose from {', '.join(LANGUAGES)}")
    return code


@router.post("/episodes/{eid}/translate")
def translate_episode(eid: int, body: RangeIn, db: Session = Depends(get_db)):
    ep = _get(db, Episode, eid)
    return ser.job(create_job(db, "translate", {"episode_id": ep.id, "shot_numbers": _numbers(ep, body),
                                                "lang": _lang(body.lang), "redo": body.redo},
                              project_id=ep.project_id, episode_id=ep.id))


class DubIn(RangeIn):
    langs: list[str] = []
    retranslate: bool = False
    revoice: bool = False


@router.post("/episodes/{eid}/dub")
def dub_episode(eid: int, body: DubIn, db: Session = Depends(get_db)):
    """One click per language: translate, record the voices, make the video and the YouTube audio track."""
    ep = _get(db, Episode, eid)
    langs = [_lang(x) for x in (body.langs or ep.project.languages or []) if x != "en"]
    if not langs:
        raise HTTPException(400, "Pick at least one dub language")
    return ser.job(create_job(db, "dub", {"episode_id": ep.id, "shot_numbers": _numbers(ep, body), "langs": langs,
                                          "retranslate": body.retranslate, "revoice": body.revoice},
                              project_id=ep.project_id, episode_id=ep.id))


@router.get("/episodes/{eid}/dubs")
def episode_dubs(eid: int, lang: str, db: Session = Depends(get_db)):
    from .models import LineDub

    ep = _get(db, Episode, eid)
    lines = [ln for ln in ep.lines if ln.kind == "voice"]
    dubs = {d.line_id: d for d in db.query(LineDub).filter(LineDub.lang == lang,
                                                           LineDub.line_id.in_([ln.id for ln in lines]))}
    out = []
    for ln in lines:
        d = dubs.get(ln.id)
        aid = (d.audio_asset_id if d else None) if lang != "en" else ln.audio_asset_id
        a = db.get(Asset, aid) if aid else None
        out.append({"line_id": ln.id, "shot_number": ln.shot_number, "speaker": ln.speaker, "source": ln.text,
                    "text": ln.text if lang == "en" else (d.text if d else ""),
                    "emotion": (ln.emotion if lang == "en" else (d.emotion if d else "")) or "",
                    "edited": bool(d and d.edited), "audio_url": storage.url(a.path) if a else None})
    return out


class DubEditIn(BaseModel):
    text: str | None = None
    emotion: str | None = None


@router.patch("/lines/{lid}/dub/{lang}")
def edit_dub(lid: int, lang: str, body: DubEditIn, db: Session = Depends(get_db)):
    """Change a translated line or its acting note by hand. Translation keeps your version."""
    from .models import LineDub

    ln = _get(db, Line, lid)
    _lang(lang)
    if lang == "en":
        if body.emotion is not None and body.emotion != ln.emotion:
            ln.emotion = body.emotion
            ln.audio_asset_id, ln.duration, ln.words = None, 0.0, []
        if body.text is not None and body.text != ln.text:
            ln.text = body.text
            ln.audio_asset_id, ln.duration, ln.words = None, 0.0, []
        db.commit()
        return {"ok": True}
    d = db.query(LineDub).filter(LineDub.line_id == lid, LineDub.lang == lang).first()
    if d is None:
        d = LineDub(line_id=lid, lang=lang)
        db.add(d)
    if body.text is not None and body.text != d.text:
        d.text, d.edited, d.audio_asset_id, d.duration = body.text, True, None, 0.0
    if body.emotion is not None and body.emotion != d.emotion:
        d.emotion, d.audio_asset_id, d.duration = body.emotion, None, 0.0
    db.commit()
    return {"ok": True}


@router.post("/episodes/{eid}/produce")
def produce(eid: int, body: RangeIn | None = None, db: Session = Depends(get_db)):
    """One click: pictures -> clips -> voices -> final video for a range of shots."""
    ep = _get(db, Episode, eid)
    return ser.job(create_job(db, "produce", {"episode_id": ep.id, "shot_numbers": _numbers(ep, body),
                                              "animate": body.animate if body else True,
                                              "redo_images": bool(body and body.redo_images),
                                              "dubs": body.dubs if body else True},
                              project_id=ep.project_id, episode_id=ep.id))


@router.get("/episodes/{eid}/estimate")
def estimate_cost(eid: int, shot_from: int | None = None, shot_to: int | None = None, redo_images: bool = False,
                  animate: bool = True, db: Session = Depends(get_db)):
    from .pipeline.estimate import estimate

    ep = _get(db, Episode, eid)
    nums = _numbers(ep, RangeIn(shot_from=shot_from, shot_to=shot_to))
    return estimate(db, ep, nums, redo_images, animate)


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


@router.post("/jobs/{jid}/cancel")
def cancel_job(jid: str, db: Session = Depends(get_db)):
    j = _get(db, Job, jid)
    if j.status not in ("queued", "running"):
        raise HTTPException(400, "This job has already finished")
    cancel_jobs(db, [j])
    db.refresh(j)
    return ser.job(j)


@router.post("/jobs/cancel-all")
def cancel_all_jobs(episode_id: int | None = None, db: Session = Depends(get_db)):
    q = db.query(Job).filter(Job.status.in_(("queued", "running")))
    if episode_id:
        q = q.filter(Job.episode_id == episode_id)
    return {"cancelled": cancel_jobs(db, q.all())}


@router.post("/jobs/{jid}/retry")
def retry_job(jid: str, db: Session = Depends(get_db)):
    j = _get(db, Job, jid)
    if j.status not in ("failed", "done", "cancelled"):
        raise HTTPException(400, "Only finished, failed or stopped jobs can be retried")
    new = create_job(db, j.type, j.params, project_id=j.project_id, episode_id=j.episode_id, shot_id=j.shot_id)
    return ser.job(new)


__all__ = ["router", "run_job"]

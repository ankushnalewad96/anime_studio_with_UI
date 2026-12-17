"""Turn database rows into JSON for the web UI."""
from sqlalchemy.orm import Session

from . import storage
from .pipeline.looks import look_key
from .models import Asset, Character, Episode, Job, Line, Project, Short, Shot, Speaker


def is_placeholder(db: Session, aid: int | None) -> bool:
    from .pipeline.generate import is_placeholder as _is

    return _is(db, aid)


def has_placeholder_images(db: Session, s: Shot) -> bool:
    from .pipeline.generate import has_placeholder_images as _has

    return _has(db, s)


def _is_action(s: Shot) -> bool:
    from .pipeline.generate import is_action

    return is_action(s)


def asset(a: Asset | None) -> dict | None:
    if a is None:
        return None
    return {"id": a.id, "kind": a.kind, "url": storage.url(a.path), "meta": a.meta or {},
            "created_at": a.created_at.isoformat() if a.created_at else None}


def _sheet_url(db: Session, aid: int | None, master_id: int | None) -> str | None:
    """A front/side/back or expression sheet, shown only while it belongs to the current master face."""
    if not aid:
        return None
    a = db.get(Asset, aid)
    if not a or (a.meta or {}).get("from_master") != master_id:
        return None
    from .pipeline.generate import SHEET_VERSION

    if (a.meta or {}).get("sheet_v", 1) < SHEET_VERSION:  # made before the crop fix (heads cut off): hidden
        return None
    return storage.url(a.path)


def _asset_url(db: Session, aid: int | None) -> str | None:
    if not aid:
        return None
    a = db.get(Asset, aid)
    return storage.url(a.path) if a else None


def character(db: Session, c: Character) -> dict:
    from .pipeline.generate import approved_face, is_toy_picture

    kept = approved_face(db, c)
    cur = db.get(Asset, c.master_asset_id) if c.master_asset_id else None
    return {"has_approved_face": kept is not None, "approved_face_url": storage.url(kept.path) if kept else None,
            "master_toy": is_toy_picture(cur),
            "id": c.id, "key": c.key, "name": c.name, "description": c.description, "aliases": c.aliases or [],
            "master_asset_id": c.master_asset_id, "master_url": _asset_url(db, c.master_asset_id),
            "master_placeholder": is_placeholder(db, c.master_asset_id), "approved": bool(c.approved),
            "sheet": c.sheet or {}, "turnaround_url": _sheet_url(db, c.turnaround_asset_id, c.master_asset_id),
            "expressions_url": _sheet_url(db, c.expressions_asset_id, c.master_asset_id),
            "face_model": c.lora_status or "", "face_model_file": c.lora_file or ""}


def speaker(s: Speaker) -> dict:
    from .pipeline.dub import LANGUAGES, gender_of, voice_for

    return {"id": s.id, "name": s.name, "voice": s.voice, "speed": s.speed, "gender": gender_of(s, s.name),
            "voices": {lang: voice_for(s, s.name, lang) for lang in LANGUAGES}}


def project(db: Session, p: Project, full: bool = True) -> dict:
    d = {"id": p.id, "name": p.name, "style_suffix": p.style_suffix, "video_style": p.video_style, "look": look_key(p),
         "languages": p.languages or []}
    if full:
        d["characters"] = [character(db, c) for c in p.characters]
        d["speakers"] = [speaker(s) for s in p.speakers]
        d["locations"] = [location(db, loc) for loc in p.locations]
        d["episodes"] = [{"id": e.id, "number": e.number, "title": e.title, "shots": len(e.shots)} for e in p.episodes]
    return d


def location(db: Session, loc) -> dict:
    return {"id": loc.id, "key": loc.key, "name": loc.name, "description": loc.description,
            "plate_url": _asset_url(db, loc.plate_asset_id), "ambience": loc.ambience or "",
            "ambience_url": _asset_url(db, loc.ambience_asset_id)}


def _auto_cam(s: Shot) -> str:
    from .pipeline.generate import auto_camera, is_action

    return auto_camera(s.prompt, is_action(s))


def _talking(db: Session, s: Shot) -> str:
    from .pipeline.generate import talking_line

    ln = talking_line(db, s)
    return ln.speaker if ln is not None else ""


def shot(db: Session, s: Shot) -> dict:
    return {
        "id": s.id, "number": s.number, "scene_number": s.scene_number, "scene_title": s.scene_title,
        "quote": s.quote, "prompt": s.prompt, "refs": s.refs or [], "animate": s.animate,
        "motion_prompt": s.motion_prompt, "memory": s.memory, "overlay_text": s.overlay_text,
        "reuse_of": s.reuse_of, "min_duration": s.min_duration, "notes": s.notes,
        "selected_images": s.selected_images or [],
        "selected_urls": [_asset_url(db, i) for i in (s.selected_images or [])],
        "placeholder": has_placeholder_images(db, s),
        "action": _is_action(s), "action_set": s.action, "end_prompt": s.end_prompt or "",
        "location": "" if s.location in (None, "-") else s.location,
        "talking": _talking(db, s),
        "camera": s.camera or "", "camera_auto": _auto_cam(s), "transition": s.transition or "cut",
        "video_asset_id": s.video_asset_id, "video_url": _asset_url(db, s.video_asset_id),
    }


def line(db: Session, ln: Line) -> dict:
    return {"id": ln.id, "shot_number": ln.shot_number, "order": ln.order, "speaker": ln.speaker,
            "kind": ln.kind, "text": ln.text, "duration": ln.duration, "emotion": ln.emotion or "",
            "audio_url": _asset_url(db, ln.audio_asset_id)}


def short(s: Short) -> dict:
    return {"id": s.id, "title": s.title, "shot_numbers": s.shot_numbers or [], "end_text": s.end_text}


def episode(db: Session, e: Episode) -> dict:
    renders = (db.query(Asset).filter(Asset.kind == "render", Asset.project_id == e.project_id)
               .order_by(Asset.id.desc()).all())
    renders = [asset(r) for r in renders if (r.meta or {}).get("episode_id") == e.id]
    return {
        "id": e.id, "project_id": e.project_id, "number": e.number, "title": e.title,
        "music_url": _asset_url(db, e.music_asset_id), "directed": bool(e.directed),
        "shots": [shot(db, s) for s in e.shots],
        "lines": [line(db, ln) for ln in e.lines],
        "shorts": [short(s) for s in e.shorts],
        "renders": renders,
    }


def job(j: Job) -> dict:
    return {"id": j.id, "type": j.type, "queue": j.queue, "status": j.status, "progress": j.progress,
            "message": j.message, "error": j.error, "params": j.params, "result": j.result,
            "episode_id": j.episode_id, "shot_id": j.shot_id,
            "created_at": j.created_at.isoformat() if j.created_at else None,
            "updated_at": j.updated_at.isoformat() if j.updated_at else None}

"""Background jobs.

The API only creates a Job row and puts it on a queue. Workers pick it up:
  queue "gpu" -> picture/clip generation (talks to ComfyUI; run 1 worker per GPU server)
  queue "cpu" -> voices, subtitles, editing (FFmpeg)
With QUEUE_MODE=inline everything runs straight away in the same process.
"""
from __future__ import annotations

import logging
import traceback

from sqlalchemy.orm import Session

from .config import get_settings
from .db import SessionLocal
from .models import Asset, Character, Episode, Job, Line, Short, Shot, Speaker

log = logging.getLogger(__name__)

GPU_TYPES = {"shot_images", "shot_clip", "character_master"}


# ---------------------------------------------------------------------------
# enqueueing
# ---------------------------------------------------------------------------
def _redis():
    from redis import Redis

    return Redis.from_url(get_settings().redis_url)


def create_job(db: Session, type_: str, params: dict, *, project_id=None, episode_id=None, shot_id=None,
               depends_on: list[str] | None = None) -> Job:
    job = Job(type=type_, params=params, queue="gpu" if type_ in GPU_TYPES else "cpu",
              project_id=project_id, episode_id=episode_id, shot_id=shot_id)
    db.add(job)
    db.commit()
    if get_settings().queue_mode == "inline":
        run_job(job.id)
        db.refresh(job)
        return job
    from rq import Queue
    from rq.job import Dependency

    q = Queue(job.queue, connection=_redis(), default_timeout=6 * 3600)
    dep = Dependency(jobs=depends_on, allow_failure=True) if depends_on else None
    q.enqueue("app.jobs.run_job", job.id, job_id=job.id, depends_on=dep, result_ttl=86400, failure_ttl=7 * 86400)
    return job


# ---------------------------------------------------------------------------
# running
# ---------------------------------------------------------------------------
def run_job(job_id: str) -> None:
    db = SessionLocal()
    job = db.get(Job, job_id)
    if job is None:
        db.close()
        return
    job.status, job.progress, job.error = "running", 0.0, ""
    db.commit()

    def progress(frac: float, msg: str = "") -> None:
        job.progress = round(max(0.0, min(1.0, frac)), 3)
        if msg:
            job.message = msg
        db.commit()

    def tick(elapsed: float) -> None:
        if int(elapsed) % 10 < 2:
            job.message = f"Waiting for the GPU… {int(elapsed)} s"
            db.commit()

    try:
        handler = HANDLERS[job.type]
        result = handler(db, job, progress, tick) or {}
        job.result, job.status, job.progress = result, "done", 1.0
        if job.type != "produce":
            job.message = "Done"
        db.commit()
    except Exception as e:  # noqa: BLE001
        from .errors import UserFacingError

        db.rollback()
        job = db.get(Job, job_id)
        job.status = "failed"
        job.error = str(e) if isinstance(e, UserFacingError) else f"{type(e).__name__}: {e}"
        job.message = "Failed"
        log.error("Job %s failed\n%s", job_id, traceback.format_exc())
        db.commit()
    finally:
        db.close()


def _shot_images(db, job, progress, tick):
    from .pipeline.generate import shot_images

    shot = db.get(Shot, job.params["shot_id"])
    progress(0.05, f"Making pictures for shot {shot.number}")
    ids = shot_images(db, shot, job.params.get("count", 2), job.params.get("seed"), on_tick=tick)
    if job.params.get("replace"):
        shot.selected_images = ids[:2]
        db.commit()
    return {"asset_ids": ids}


def _shot_clip(db, job, progress, tick):
    from .pipeline.generate import shot_clip

    shot = db.get(Shot, job.params["shot_id"])
    progress(0.05, f"Animating shot {shot.number}")
    return {"asset_id": shot_clip(db, shot, job.params.get("seed"), on_tick=tick)}


def _character_master(db, job, progress, tick):
    from .pipeline.generate import character_master

    ch = db.get(Character, job.params["character_id"])
    progress(0.05, f"Making a master picture for {ch.name}")
    return {"asset_id": character_master(db, ch, job.params.get("seed"), on_tick=tick)}


def _voices(db, job, progress, tick):
    from . import storage
    from .pipeline.voice import DEFAULT_VOICES, synthesize, word_timings

    ep = db.get(Episode, job.params["episode_id"])
    shots = set(job.params.get("shot_numbers") or [s.number for s in ep.shots])
    redo = job.params.get("redo", False)
    speakers = {s.name: s for s in db.query(Speaker).filter(Speaker.project_id == ep.project_id)}
    todo = [ln for ln in ep.lines if ln.kind == "voice" and ln.shot_number in shots and (redo or not ln.audio_asset_id)]
    for i, ln in enumerate(todo):
        sp = speakers.get(ln.speaker)
        voice = sp.voice if sp else DEFAULT_VOICES.get(ln.speaker, "am_michael")
        speed = sp.speed if sp else 1.0
        rel, out = storage.new_path(f"projects/{ep.project_id}/ep{ep.number}/voice", ".wav",
                                    f"shot{ln.shot_number:03d}_{ln.order}_{ln.id}")
        ln.duration = round(synthesize(ln.text, voice, speed, out), 3)
        ln.words = word_timings(out)
        a = Asset(project_id=ep.project_id, kind="audio", path=rel, meta={"line_id": ln.id, "voice": voice})
        db.add(a)
        db.flush()
        ln.audio_asset_id = a.id
        db.commit()
        progress((i + 1) / max(1, len(todo)), f"Voiced shot {ln.shot_number} ({i + 1}/{len(todo)})")
    return {"lines": len(todo)}


def _render_episode(db, job, progress, tick):
    from .pipeline.assemble import render

    ep = db.get(Episode, job.params["episode_id"])
    nums = job.params.get("shot_numbers") or [s.number for s in ep.shots]
    name = f"EP{ep.number:02d}_shots{min(nums)}-{max(nums)}_{job.id[:6]}"
    res = render(db, ep, nums, f"projects/{ep.project_id}/ep{ep.number}/renders", name, progress=progress)
    a = Asset(project_id=ep.project_id, kind="render", path=res["video"],
              meta={**res, "episode_id": ep.id, "shots": [min(nums), max(nums)], "format": "16:9"})
    db.add(a)
    db.commit()
    return {**res, "asset_id": a.id}


def _render_short(db, job, progress, tick):
    from .pipeline.assemble import render

    short = db.get(Short, job.params["short_id"])
    ep = short.episode
    name = f"EP{ep.number:02d}_short{short.id}_{job.id[:6]}"
    res = render(db, ep, short.shot_numbers, f"projects/{ep.project_id}/ep{ep.number}/renders", name,
                 portrait=True, end_text=short.end_text, progress=progress)
    a = Asset(project_id=ep.project_id, kind="render", path=res["video"],
              meta={**res, "episode_id": ep.id, "short_id": short.id, "title": short.title, "format": "9:16"})
    db.add(a)
    db.commit()
    return {**res, "asset_id": a.id}


def _produce(db, job, progress, tick):
    """One click: pictures -> clips -> voices -> edit, for a range of shots."""
    ep = db.get(Episode, job.params["episode_id"])
    nums = job.params["shot_numbers"]
    shots = [s for s in ep.shots if s.number in nums]
    created: list[str] = []
    img_jobs: dict[int, str] = {}
    from .pipeline.generate import has_placeholder_images, is_placeholder, resolve_refs
    from .runtime import runtime_value

    real_mode = runtime_value(db, "gen_backend") != "mock"
    redo = bool(job.params.get("redo_images"))

    # In GPU mode, test-mode placeholder masters are replaced first, so the shots use real faces.
    master_jobs: dict[int, str] = {}
    if real_mode:
        for s in shots:
            if s.reuse_of:
                continue
            try:
                chars = resolve_refs(db, ep.project, s.refs or [])
            except Exception:
                continue  # the shot job will explain the problem
            for c in chars:
                if c.master_asset_id and c.id not in master_jobs and is_placeholder(db, c.master_asset_id):
                    j = create_job(db, "character_master", {"character_id": c.id, "seed": None},
                                   project_id=ep.project_id)
                    master_jobs[c.id] = j.id
                    created.append(j.id)

    for s in shots:
        if s.reuse_of:
            continue
        placeholder = real_mode and has_placeholder_images(db, s)
        if redo or placeholder or not s.selected_images:
            j = create_job(db, "shot_images", {"shot_id": s.id, "count": 2, "replace": redo or placeholder},
                           project_id=ep.project_id,
                           episode_id=ep.id, shot_id=s.id,
                           depends_on=list(master_jobs.values()) or None)
            img_jobs[s.number] = j.id
            created.append(j.id)
    clip_jobs = []
    from .pipeline.generate import clip_mode

    if job.params.get("animate", True) and clip_mode(db) == "ai":
        for s in shots:
            if s.animate and not s.video_asset_id:
                dep = img_jobs.get(s.reuse_of or s.number)
                j = create_job(db, "shot_clip", {"shot_id": s.id}, project_id=ep.project_id, episode_id=ep.id,
                               shot_id=s.id, depends_on=[dep] if dep else None)
                clip_jobs.append(j.id)
                created.append(j.id)
    v = create_job(db, "voices", {"episode_id": ep.id, "shot_numbers": nums}, project_id=ep.project_id,
                   episode_id=ep.id)
    created.append(v.id)
    r = create_job(db, "render_episode", {"episode_id": ep.id, "shot_numbers": nums}, project_id=ep.project_id,
                   episode_id=ep.id, depends_on=list(img_jobs.values()) + clip_jobs + [v.id])
    created.append(r.id)
    progress(1.0, f"Queued {len(created)} jobs")
    return {"jobs": created, "render_job": r.id}


HANDLERS = {
    "shot_images": _shot_images,
    "shot_clip": _shot_clip,
    "character_master": _character_master,
    "voices": _voices,
    "render_episode": _render_episode,
    "render_short": _render_short,
    "produce": _produce,
}

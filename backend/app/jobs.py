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
from .errors import UserFacingError
from .models import Asset, Character, Episode, Job, Line, Short, Shot, Speaker

log = logging.getLogger(__name__)

GPU_TYPES = {"shot_images", "shot_clip", "character_master", "character_turnaround", "character_expressions",
             "train_face", "location_plate", "sound", "scene_music", "location_ambience", "lipsync"}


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


def cancel_jobs(db: Session, jobs: list[Job]) -> int:
    """Stop jobs: queued ones never start, running ones are stopped and the GPU is told to drop its work."""
    from .pipeline.generate import comfy_client, server_urls

    active = [j for j in jobs if j.status in ("queued", "running")]
    if not active:
        return 0
    gpu_running = any(j.status == "running" and j.queue == "gpu" for j in active)
    for j in active:
        was_running = j.status == "running"
        j.status, j.message = "cancelled", "Stopped"
        db.commit()
        if get_settings().queue_mode == "inline":
            continue
        try:
            from rq.command import send_stop_job_command
            from rq.job import Job as RQJob

            conn = _redis()
            if was_running:
                send_stop_job_command(conn, j.id)
            else:
                RQJob.fetch(j.id, connection=conn).cancel(enqueue_dependents=True)
        except Exception as e:  # noqa: BLE001  (already finished, or gone from Redis)
            log.info("Could not stop RQ job %s: %s", j.id, e)
    if gpu_running:
        # Tell the GPU server(s) to stop the picture/clip being made right now and forget queued ones
        urls = set(server_urls(db, "image")) | set(server_urls(db, "video"))
        for u in urls:
            try:
                c = comfy_client(db, u)
                c.interrupt(clear_queue=True)
            except Exception as e:  # noqa: BLE001
                log.info("Could not interrupt %s: %s", u, e)
    return len(active)


# ---------------------------------------------------------------------------
# running
# ---------------------------------------------------------------------------
def run_job(job_id: str) -> None:
    db = SessionLocal()
    job = db.get(Job, job_id)
    if job is None:
        db.close()
        return
    if job.status == "cancelled":  # stopped from the Jobs panel before it started
        db.close()
        return
    job.status, job.progress, job.error = "running", 0.0, ""
    db.commit()

    def progress(frac: float, msg: str = "") -> None:
        job.progress = round(max(0.0, min(1.0, frac)), 3)
        if msg:
            job.message = msg
        db.commit()

    def tick(elapsed: float, state: str = "") -> None:
        if int(elapsed) % 10 < 2:
            t = f"{int(elapsed) // 60} min {int(elapsed) % 60:02d} s" if elapsed >= 60 else f"{int(elapsed)} s"
            if state == "running" and elapsed >= 180:
                msg = (f"Working on the GPU… {t} (the first picture after a pod start loads the models from "
                       "the network disk, which can take a few minutes; it stops by itself after 15 minutes)")
            elif state == "running":
                msg = f"Working on the GPU… {t}"
            elif state.startswith("waiting"):
                msg = f"In line on the GPU ({state.split()[1]} ahead)… {t}"
            else:
                msg = f"Waiting for the GPU… {t}"
            step = getattr(tick, "step", "")
            job.message = f"{step}: {msg}" if step else msg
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
        db.refresh(job)
        if job.status == "cancelled":
            return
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
    _drop_stale_clip(db, shot)
    db.commit()
    return {"asset_ids": ids}


def _drop_stale_clip(db, shot) -> None:
    """A clip made from an older picture no longer matches the shot: drop it so a new one is made."""
    if not shot.video_asset_id or not shot.selected_images:
        return
    clip = db.get(Asset, shot.video_asset_id)
    meta = (clip.meta or {}) if clip else {}
    if clip and not meta.get("uploaded") and meta.get("from_image") not in (None, shot.selected_images[0]):
        shot.video_asset_id = None


def _shot_clip(db, job, progress, tick):
    from .pipeline.generate import shot_clip

    shot = db.get(Shot, job.params["shot_id"])
    progress(0.05, f"Animating shot {shot.number}")
    return {"asset_id": shot_clip(db, shot, job.params.get("seed"), on_tick=tick)}


def _character_master(db, job, progress, tick):
    from .pipeline.generate import character_master

    ch = db.get(Character, job.params["character_id"])
    progress(0.05, f"Making a master picture for {ch.name}")
    return {"asset_id": character_master(db, ch, job.params.get("seed"), on_tick=tick,
                                                  new_face=bool(job.params.get("new_face")))}


def _train_face(db, job, progress, tick):
    from .pipeline.faces import ready, train

    ch = db.get(Character, job.params["character_id"])
    if ready(ch) and not job.params.get("redo"):
        return {"file": ch.lora_file, "skipped": True}
    progress(0.02, f"Training {ch.name}'s face (about 1 to 2 hours, once)")
    return {"file": train(db, ch, progress, tick, steps=int(job.params.get("steps") or 1500))}


def _character_expressions(db, job, progress, tick):
    from .pipeline.generate import character_expressions

    ch = db.get(Character, job.params["character_id"])
    progress(0.05, f"Making the expression sheet for {ch.name}")
    return {"asset_id": character_expressions(db, ch, on_tick=tick)}


def _character_turnaround(db, job, progress, tick):
    from .pipeline.generate import character_turnaround

    ch = db.get(Character, job.params["character_id"])
    progress(0.05, f"Making the front/side/back sheet for {ch.name}")
    return {"asset_id": character_turnaround(db, ch, on_tick=tick)}


def _location_plate(db, job, progress, tick):
    from .models import Location
    from .pipeline.generate import location_plate

    loc = db.get(Location, job.params["location_id"])
    progress(0.05, f"Making the empty picture of {loc.name}")
    return {"asset_id": location_plate(db, loc, on_tick=tick)}


def _lipsync(db, job, progress, tick):
    from .pipeline.generate import shot_lipsync

    shot = db.get(Shot, job.params["shot_id"])
    progress(0.05, f"Lip sync for shot {shot.number}")
    return {"asset_id": shot_lipsync(db, shot, on_tick=tick)}


def _sound(db, job, progress, tick):
    from .pipeline.sound import make_all

    ep = db.get(Episode, job.params["episode_id"])
    made = make_all(db, ep, on_tick=tick, progress=progress, redo=bool(job.params.get("redo")))
    progress(1.0, f"Made {made['music']} music tracks, {made['ambience']} room sounds, {made['sfx']} sound effects")
    return made


def _scene_music(db, job, progress, tick):
    from .pipeline.sound import make_scene_music

    ep = db.get(Episode, job.params["episode_id"])
    progress(0.05, f"Music for scene {job.params['scene']}")
    return {"asset_id": make_scene_music(db, ep, int(job.params["scene"]), on_tick=tick)}


def _location_ambience(db, job, progress, tick):
    from .models import Location
    from .pipeline.sound import make_ambience

    loc = db.get(Location, job.params["location_id"])
    progress(0.05, f"Room sound for {loc.name}")
    return {"asset_id": make_ambience(db, loc, on_tick=tick)}


def _voices(db, job, progress, tick):
    """Record the lines of an episode in one language (English by default)."""
    from . import storage
    from .models import LineDub
    from .pipeline.dub import free_comfyui, voice_server
    from .pipeline.voice import synthesize_line, word_timings

    ep = db.get(Episode, job.params["episode_id"])
    lang = job.params.get("lang") or "en"
    shots = set(job.params.get("shot_numbers") or [s.number for s in ep.shots])
    redo = job.params.get("redo", False)
    speakers = {s.name: s for s in db.query(Speaker).filter(Speaker.project_id == ep.project_id)}
    lines = [ln for ln in ep.lines if ln.kind == "voice" and ln.shot_number in shots]
    if lang == "en":
        todo = [(ln, ln) for ln in lines if redo or not ln.audio_asset_id]
    else:
        dubs = {d.line_id: d for d in db.query(LineDub).filter(LineDub.lang == lang,
                                                                LineDub.line_id.in_([ln.id for ln in lines]))}
        missing = [ln.shot_number for ln in lines if not (dubs.get(ln.id) and dubs[ln.id].text.strip())]
        if missing:
            raise UserFacingError(f"Translate first: shots {sorted(set(missing))[:10]} have no {lang} text yet.")
        todo = [(ln, dubs[ln.id]) for ln in lines if redo or not dubs[ln.id].audio_asset_id]
    if todo and voice_server(db)[0]:
        progress(0.01, "Making room on the GPU for the voice models")
        free_comfyui(db)
    for i, (ln, target) in enumerate(todo):
        rel, out = storage.new_path(f"projects/{ep.project_id}/ep{ep.number}/voice/{lang}", ".wav",
                                    f"shot{ln.shot_number:03d}_{ln.order}_{ln.id}")
        emotion = (target.emotion if lang != "en" else ln.emotion) or ln.emotion or ""
        secs, voice = synthesize_line(db, target.text, lang, speakers.get(ln.speaker), ln.speaker, emotion, out,
                                      seed=1000 + ln.id)
        target.duration = round(secs, 3)
        if lang == "en":
            ln.words = word_timings(out)
        a = Asset(project_id=ep.project_id, kind="audio", path=rel,
                  meta={"line_id": ln.id, "voice": voice, "lang": lang, "emotion": emotion})
        db.add(a)
        db.flush()
        target.audio_asset_id = a.id
        db.commit()
        progress((i + 1) / max(1, len(todo)), f"Voiced shot {ln.shot_number} in {lang} ({i + 1}/{len(todo)})")
    return {"lines": len(todo), "lang": lang}


def _translate(db, job, progress, tick):
    """Translate an episode's lines for dubbing (and write an acting note per line)."""
    from .models import LineDub
    from .pipeline.dub import LANGUAGES, translate

    ep = db.get(Episode, job.params["episode_id"])
    lang = job.params["lang"]
    if lang not in LANGUAGES:
        raise UserFacingError(f"Unknown language: {lang}")
    redo = job.params.get("redo", False)
    shots = set(job.params.get("shot_numbers") or [s.number for s in ep.shots])
    lines = [ln for ln in ep.lines if ln.kind == "voice" and ln.shot_number in shots]
    existing = {d.line_id: d for d in db.query(LineDub).filter(LineDub.lang == lang,
                                                               LineDub.line_id.in_([ln.id for ln in lines]))}
    if lang == "en":
        todo = [ln for ln in lines if redo or not ln.emotion]
    else:
        todo = [ln for ln in lines if not (existing.get(ln.id) and existing[ln.id].edited)
                and (redo or not existing.get(ln.id) or not existing[ln.id].text.strip())]
    if not todo:
        return {"lines": 0, "lang": lang}
    project = ep.project
    chars = "; ".join(f"{c.name}: {c.description[:140]}" for c in project.characters)
    context = (f"Anime series '{project.name}', episode {ep.number} '{ep.title}'. "
               f"First-person narration by Yuto. Characters: {chars}")
    progress(0.05, f"Translating {len(todo)} lines")
    result = translate(db, [{"id": ln.id, "speaker": ln.speaker, "text": ln.text} for ln in todo], lang, context)
    by_id = {r["id"]: r for r in result}
    for ln in todo:
        r = by_id.get(ln.id) or {}
        if lang == "en":
            ln.emotion = r.get("emotion", "")
            continue
        d = existing.get(ln.id)
        if d is None:
            d = LineDub(line_id=ln.id, lang=lang)
            db.add(d)
        if (r.get("text") or "").strip() and r["text"] != d.text:
            d.text = r["text"].strip()
            d.audio_asset_id = None  # new words need a new recording
        d.emotion = r.get("emotion", "") or ln.emotion
    db.commit()
    return {"lines": len(todo), "lang": lang}


def _render_episode(db, job, progress, tick):
    from .pipeline.assemble import render

    ep = db.get(Episode, job.params["episode_id"])
    nums = job.params.get("shot_numbers") or [s.number for s in ep.shots]
    lang = job.params.get("lang") or "en"
    tag = "" if lang == "en" else f"_{lang}"
    name = f"EP{ep.number:02d}_shots{min(nums)}-{max(nums)}{tag}_{job.id[:6]}"
    res = render(db, ep, nums, f"projects/{ep.project_id}/ep{ep.number}/renders", name, progress=progress,
                 lang=lang)
    a = Asset(project_id=ep.project_id, kind="render", path=res["video"],
              meta={**res, "episode_id": ep.id, "shots": [min(nums), max(nums)], "format": "16:9", "lang": lang})
    db.add(a)
    db.commit()
    return {**res, "asset_id": a.id}


def _dub_track(db, job, progress, tick):
    """An audio-only track in another language that fits the English video's timing (for YouTube's
    'add a dubbed audio track' feature)."""
    from .pipeline.assemble import render_dub_track

    ep = db.get(Episode, job.params["episode_id"])
    nums = job.params.get("shot_numbers") or [s.number for s in ep.shots]
    lang = job.params["lang"]
    name = f"EP{ep.number:02d}_shots{min(nums)}-{max(nums)}_{lang}_audio_{job.id[:6]}"
    res = render_dub_track(db, ep, nums, lang, f"projects/{ep.project_id}/ep{ep.number}/renders", name)
    a = Asset(project_id=ep.project_id, kind="render", path=res["audio"],
              meta={**res, "episode_id": ep.id, "shots": [min(nums), max(nums)], "format": "audio", "lang": lang})
    db.add(a)
    db.commit()
    return {**res, "asset_id": a.id}


def _dub(db, job, progress, tick):
    """One click per language: translate -> voices -> dubbed video + YouTube audio track."""
    ep = db.get(Episode, job.params["episode_id"])
    nums = job.params["shot_numbers"]
    created = []
    for lang in job.params["langs"]:
        base = {"episode_id": ep.id, "shot_numbers": nums, "lang": lang}
        t = create_job(db, "translate", {**base, "redo": bool(job.params.get("retranslate"))},
                       project_id=ep.project_id, episode_id=ep.id)
        v = create_job(db, "voices", {**base, "redo": bool(job.params.get("revoice"))},
                       project_id=ep.project_id, episode_id=ep.id, depends_on=[t.id])
        r = create_job(db, "render_episode", base, project_id=ep.project_id, episode_id=ep.id, depends_on=[v.id])
        a = create_job(db, "dub_track", base, project_id=ep.project_id, episode_id=ep.id, depends_on=[v.id])
        created += [t.id, v.id, r.id, a.id]
    progress(1.0, f"Queued {len(created)} jobs")
    return {"jobs": created}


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


def _with_younger_self_first(db, chars):
    """Yuto at 30's face is made from Yuto at 18's, so the younger self's face is made first."""
    from .models import Character
    from .pipeline.sheets import same_person_key

    out = []
    for c in chars:
        key = same_person_key(c.key)
        if key:
            base = db.query(Character).filter(Character.project_id == c.project_id, Character.key == key).first()
            if base is not None and base not in out:
                out.append(base)
        if c not in out:
            out.append(c)
    return out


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
            for c in _with_younger_self_first(db, chars):
                if c.master_asset_id and c.id not in master_jobs and is_placeholder(db, c.master_asset_id):
                    j = create_job(db, "character_master", {"character_id": c.id, "seed": None},
                                   project_id=ep.project_id)
                    master_jobs[c.id] = j.id
                    created.append(j.id)

    if real_mode:
        # The one manual step: you approve each face once. New or changed faces stop the run here.
        needed: dict[int, Character] = {}
        for s in shots:
            try:
                for c in resolve_refs(db, ep.project, s.refs or []):
                    if c.master_asset_id or c.id in master_jobs:
                        needed[c.id] = c
            except Exception:
                pass
        waiting = [c.name for c in needed.values() if c.id in master_jobs or not c.approved]
        if waiting:
            made = [needed[i].name for i in master_jobs]
            raise UserFacingError(
                (f"Making new faces for {', '.join(made)}. " if made else "")
                + f"Waiting for your OK on these faces: {', '.join(waiting)}. Open the series page, check each "
                "character's picture and press Approve (or Generate for a new one), then press the button again.")

    # The director pass (instant, no GPU): framing, camera move, pacing and cuts, once per episode.
    # It runs before any picture is made, so the pictures already use the chosen framing.
    from .pipeline.generate import _truthy as _director_on

    if not ep.directed and _director_on(runtime_value(db, "auto_director")):
        from .pipeline.director import auto_direct

        auto_direct(ep)
        db.commit()
        shots = [s for s in ep.shots if s.number in nums]

    # Studio model sheets: front/side/back views and an expression sheet for every approved face (once)
    sheet_jobs: list[str] = []
    loc_done: set[int] = set()
    if real_mode:
        done_ids: set[int] = set()
        for s in shots:
            if s.reuse_of:
                continue
            try:
                chars = resolve_refs(db, ep.project, s.refs or [])
            except Exception:
                continue
            for c in chars:
                if c.id in done_ids or not c.master_asset_id or not c.approved:
                    continue
                done_ids.add(c.id)
                for kind, aid in (("character_expressions", c.expressions_asset_id),
                                  ("character_turnaround", c.turnaround_asset_id)):
                    a = db.get(Asset, aid) if aid else None
                    from .pipeline.generate import SHEET_VERSION

                    if a is None or (a.meta or {}).get("from_master") != c.master_asset_id \
                            or (a.meta or {}).get("sheet_v", 1) < SHEET_VERSION:
                        j = create_job(db, kind, {"character_id": c.id}, project_id=ep.project_id)
                        sheet_jobs.append(j.id)
                        created.append(j.id)

    # Trained faces: each approved character is trained once on the pod (then reused forever)
    face_jobs: dict[int, str] = {}
    from .pipeline.dub import voice_server
    from .pipeline.faces import ready
    from .pipeline.generate import _truthy, image_model

    if real_mode and voice_server(db)[0] and image_model(db).startswith("qwen") and \
            _truthy(runtime_value(db, "auto_train")):
        for s in shots:
            if s.reuse_of:
                continue
            try:
                chars = resolve_refs(db, ep.project, s.refs or [])
            except Exception:
                continue
            for c in chars:
                if c.master_asset_id and c.approved and not ready(c) and c.lora_status != "training" \
                        and c.id not in face_jobs:
                    j = create_job(db, "train_face", {"character_id": c.id}, project_id=ep.project_id)
                    face_jobs[c.id] = j.id
                    created.append(j.id)

    # Location sheets: one empty picture of every place used, made once, before the shots
    if real_mode:
        from .pipeline.locations import fill_locations, location_of

        if fill_locations(db, ep.project):
            db.commit()
        for s in shots:
            loc = None if s.reuse_of else location_of(db, s)
            if loc and loc.id not in loc_done:
                loc_done.add(loc.id)
                from .pipeline.generate import plate_is_old

                if plate_is_old(db, loc):  # missing, test picture, or made before the no-people fix
                    j = create_job(db, "location_plate", {"location_id": loc.id}, project_id=ep.project_id)
                    sheet_jobs.append(j.id)
                    created.append(j.id)

    for s in shots:
        if s.reuse_of:
            continue
        placeholder = real_mode and has_placeholder_images(db, s)
        if redo or placeholder or not s.selected_images:
            j = create_job(db, "shot_images", {"shot_id": s.id, "count": 2, "replace": redo or placeholder},
                           project_id=ep.project_id,
                           episode_id=ep.id, shot_id=s.id,
                           depends_on=list(master_jobs.values()) + list(face_jobs.values()) + sheet_jobs or None)
            img_jobs[s.number] = j.id
            created.append(j.id)
    clip_jobs = []
    from .pipeline.generate import clip_mode

    from .pipeline.generate import _truthy as _on, talking_line

    lipsync = real_mode and clip_mode(db) == "ai" and _on(runtime_value(db, "auto_lipsync"))
    talking = {s.id for s in shots if lipsync and talking_line(db, s) is not None}
    if job.params.get("animate", True) and clip_mode(db) == "ai":
        every = bool(job.params.get("animate_all", True))
        for s in shots:
            new_pics = (s.reuse_of or s.number) in img_jobs
            if s.id in talking:
                continue  # made with lip sync after the voices instead
            if (s.animate or every) and (not s.video_asset_id or new_pics):
                dep = img_jobs.get(s.reuse_of or s.number)
                j = create_job(db, "shot_clip", {"shot_id": s.id}, project_id=ep.project_id, episode_id=ep.id,
                               shot_id=s.id, depends_on=[dep] if dep else None)
                clip_jobs.append(j.id)
                created.append(j.id)
    from .pipeline.dub import voice_server

    acting = None
    if voice_server(db)[0]:  # the voice server also writes an acting note (emotion) for each line
        acting = create_job(db, "translate", {"episode_id": ep.id, "shot_numbers": nums, "lang": "en"},
                            project_id=ep.project_id, episode_id=ep.id)
        created.append(acting.id)
    v = create_job(db, "voices", {"episode_id": ep.id, "shot_numbers": nums}, project_id=ep.project_id,
                   episode_id=ep.id, depends_on=[acting.id] if acting else None)
    created.append(v.id)
    for s in shots:
        if s.id in talking:
            cur = db.get(Asset, s.video_asset_id) if s.video_asset_id else None
            new_pics = (s.reuse_of or s.number) in img_jobs
            if cur is None or not (cur.meta or {}).get("lipsync") or new_pics:
                dep = img_jobs.get(s.reuse_of or s.number)
                j = create_job(db, "lipsync", {"shot_id": s.id}, project_id=ep.project_id, episode_id=ep.id,
                               shot_id=s.id, depends_on=[v.id] + ([dep] if dep else []))
                clip_jobs.append(j.id)
                created.append(j.id)
    sound = None
    if real_mode and job.params.get("sound", True) and _truthy(runtime_value(db, "auto_sound")):
        # Scene music, room sound and effects (after the voices, so the music fits each scene's length)
        sound = create_job(db, "sound", {"episode_id": ep.id}, project_id=ep.project_id, episode_id=ep.id,
                           depends_on=[v.id])
        created.append(sound.id)
    r = create_job(db, "render_episode", {"episode_id": ep.id, "shot_numbers": nums}, project_id=ep.project_id,
                   episode_id=ep.id, depends_on=list(img_jobs.values()) + clip_jobs + [v.id] +
                   ([sound.id] if sound else []))
    created.append(r.id)
    langs = [x for x in (ep.project.languages or []) if x != "en"]
    if langs and acting is not None and job.params.get("dubs", True):
        # Dubbed versions follow by themselves: translate -> voices -> video + YouTube audio track
        d = create_job(db, "dub", {"episode_id": ep.id, "shot_numbers": nums, "langs": langs},
                       project_id=ep.project_id, episode_id=ep.id, depends_on=[r.id])
        created.append(d.id)
    progress(1.0, f"Queued {len(created)} jobs")
    return {"jobs": created, "render_job": r.id}


HANDLERS = {
    "shot_images": _shot_images,
    "translate": _translate,
    "dub_track": _dub_track,
    "dub": _dub,
    "shot_clip": _shot_clip,
    "character_master": _character_master,
    "character_turnaround": _character_turnaround,
    "location_plate": _location_plate,
    "sound": _sound,
    "lipsync": _lipsync,
    "scene_music": _scene_music,
    "location_ambience": _location_ambience,
    "train_face": _train_face,
    "character_expressions": _character_expressions,
    "voices": _voices,
    "render_episode": _render_episode,
    "render_short": _render_short,
    "produce": _produce,
}

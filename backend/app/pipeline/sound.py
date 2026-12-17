"""Music and sound, all made on the GPU pod with free models:

* Scene music: one instrumental film-score track per scene with ACE-Step 1.5 (MIT licence). The mood
  is guessed from the scene's words (sad, tense, hopeful, playful) and can be changed.
* Room sound: each location's quiet background sound (train rumble, birds, rain) with Stable Audio
  Open 1.0, looped under every shot in that place.
* Sound effects: the pack's "SFX:" lines (e.g. "phone alarm, three beeps") with Stable Audio Open.

When the models are missing, the pod downloads them once by itself (through the voice server).
"""
from __future__ import annotations

import logging
import random
import re
import time
from pathlib import Path

import numpy as np
import requests
import soundfile as sf
from sqlalchemy.orm import Session

from .. import storage
from ..errors import UserFacingError
from ..models import Asset, Episode, Line, Location
from ..runtime import runtime_value

log = logging.getLogger(__name__)

BASE_TAGS = "instrumental, no vocals, cinematic Japanese anime film score, high quality mix"
MOODS = [  # (words that suggest it, tags, bpm, key)
    (r"tense|shock|heart attack|clutch|collaps|fight|punch|danger|chase|panic|frozen",
     "tense suspenseful, low strings, pulsing synth, deep drums, dark", 100, "D minor"),
    (r"sad|lonely|alone|tear|cry|rain|died|death|empty|regret|grave|hospital|tired",
     "sad emotional, soft solo piano, gentle strings, slow, melancholic", 70, "A minor"),
    (r"funny|comedic|awkward|sweat drop|embarrass|laugh",
     "playful light comedic, pizzicato strings, woodwinds, bouncy", 112, "G major"),
    (r"hope|spring|cherry|smile|determined|bright|new|again|morning|sunlight",
     "hopeful uplifting, warm piano, soaring strings, light percussion, emotional rise", 92, "C major"),
]
DEFAULT_MOOD = ("gentle cinematic, soft piano and strings, calm", 84, "F major")


def guess_mood(text: str) -> str:
    """The music mood for a scene, from its words (the most frequent mood wins)."""
    text = (text or "").lower()
    best, hits = DEFAULT_MOOD[0], 0
    for words, tags, _, _ in MOODS:
        n = len(re.findall(words, text))
        if n > hits:
            best, hits = tags, n
    return best


def _music_settings(mood: str) -> tuple[int, str]:
    for _, tags, bpm, key in MOODS:
        if tags == mood:
            return bpm, key
    return DEFAULT_MOOD[1], DEFAULT_MOOD[2]


def scenes(episode: Episode) -> dict[int, list]:
    out: dict[int, list] = {}
    for s in sorted(episode.shots, key=lambda x: x.number):
        out.setdefault(s.scene_number, []).append(s)
    return out


def fill_music_plan(episode: Episode) -> bool:
    """Every scene gets a music mood (guessed once; you can change it). True if anything changed."""
    plan = dict(episode.music_plan or {})
    changed = False
    for n, shots in scenes(episode).items():
        k = str(n)
        if k not in plan or not plan[k].get("mood"):
            words = " ".join([shots[0].scene_title or ""] * 3 + [s.prompt or "" for s in shots] +
                             [s.motion_prompt or "" for s in shots])
            plan[k] = {**plan.get(k, {}), "mood": guess_mood(words)}
            changed = True
    if changed:
        episode.music_plan = plan
    return changed


def scene_seconds(episode: Episode, scene: int) -> float:
    """How long a scene plays: from the voices when they exist, else about 4 seconds a shot."""
    shots = scenes(episode).get(scene, [])
    nums = {s.number for s in shots}
    voiced = sum(ln.duration for ln in episode.lines if ln.shot_number in nums and ln.kind == "voice")
    est = voiced + 1.0 * len(shots) if voiced else 4.0 * len(shots)
    return float(min(240.0, max(20.0, est)))


# -- running on the pod ---------------------------------------------------------------------------

def _client(db: Session):
    from .generate import _server, comfy_client

    return comfy_client(db, _server(db, "video"))


def ensure_models(db: Session, client, files, what: str, on_tick=None, timeout_s: int = 3600) -> None:
    """Make sure the pod has these model files; if not, ask the pod to download them (once)."""
    from .dub import _headers, voice_server

    missing = [f for f in files if f.filename not in client.model_files(f.node, f.field)]
    if not missing:
        return
    url, pw = voice_server(db)
    if not url:
        raise UserFacingError(
            f"The {what} model is not on the pod yet ({', '.join(f.filename for f in missing)}). Put the voice "
            "server address in Settings so the pod can download it by itself, or run download_models.py on the pod.")
    for f in missing:
        r = requests.post(f"{url}/models/fetch", json={"folder": f.folder, "filename": f.filename, "url": f.url},
                          headers=_headers(pw), timeout=60)
        if r.status_code == 404:
            raise UserFacingError("The pod's voice server is too old for this. Run the setup command on the pod "
                                  "again (it updates itself), then press Retry.")
        r.raise_for_status()
    start = time.time()
    while True:
        states = []
        for f in missing:
            r = requests.get(f"{url}/models/fetch/{f.folder}/{f.filename}", headers=_headers(pw), timeout=30)
            r.raise_for_status()
            states.append(r.json())
        bad = [s for s in states if s.get("state") in ("failed", "missing")]
        if bad:
            raise UserFacingError(f"The pod could not download the {what} model: {bad[0].get('error', 'unknown')}")
        if all(s.get("state") == "done" for s in states):
            return
        if on_tick:
            on_tick.step = f"The pod is downloading the {what} model (only once, about 5 to 15 minutes)"
            on_tick(time.time() - start, "running")
        if time.time() - start > timeout_s:
            raise UserFacingError(f"Downloading the {what} model took too long. Press Retry.")
        time.sleep(10)


def _save_audio(data: bytes, folder: str) -> str:
    rel, out = storage.new_path(folder, ".flac")
    out.write_bytes(data)
    return rel


def _mock_audio(seconds: float, folder: str, seed: int, tone: float) -> str:
    """Test mode: a quiet tone instead of AI audio."""
    sr = 48000
    t = np.arange(int(seconds * sr)) / sr
    rng = np.random.default_rng(seed)
    data = (0.05 * np.sin(2 * np.pi * tone * t) + 0.005 * rng.standard_normal(len(t))).astype(np.float32)
    rel, out = storage.new_path(folder, ".flac")
    sf.write(out, data, sr)
    return rel


def make_scene_music(db: Session, episode: Episode, scene: int, seed: int | None = None, on_tick=None) -> int:
    from .backends.workflows import ACE_STEP_FILE, ace_step_graph

    fill_music_plan(episode)
    plan = dict(episode.music_plan or {})
    mood = plan[str(scene)]["mood"]
    seconds = scene_seconds(episode, scene)
    seed = seed if seed is not None else random.randint(1, 2**30)
    folder = f"projects/{episode.project_id}/ep{episode.number}/music"
    backend = runtime_value(db, "gen_backend")
    if backend == "mock":
        rel = _mock_audio(seconds, folder, seed, 220.0)
    else:
        client = _client(db)
        ensure_models(db, client, [ACE_STEP_FILE], "music", on_tick)
        bpm, key = _music_settings(mood)
        graph, node = ace_step_graph(f"{mood}, {BASE_TAGS}", seconds, seed, bpm, key)
        if on_tick:
            on_tick.step = f"Music for scene {scene}"
        rel = _save_audio(client.run(graph, node, on_tick=on_tick)[0][1], folder)
    a = Asset(project_id=episode.project_id, kind="music", path=rel,
              meta={"scene": scene, "mood": mood, "seconds": seconds, "seed": seed, "backend": backend})
    db.add(a)
    db.flush()
    plan[str(scene)] = {**plan[str(scene)], "asset_id": a.id}
    episode.music_plan = plan
    db.commit()
    return a.id


def _sfx(db: Session, prompt: str, seconds: float, folder: str, seed: int, on_tick=None) -> str:
    from .backends.workflows import SAO_FILES, stable_audio_graph

    if runtime_value(db, "gen_backend") == "mock":
        return _mock_audio(seconds, folder, seed, 440.0)
    client = _client(db)
    ensure_models(db, client, SAO_FILES, "sound effects", on_tick)
    graph, node = stable_audio_graph(f"{prompt}, high quality, clean recording", seconds, seed)
    return _save_audio(client.run(graph, node, on_tick=on_tick)[0][1], folder)


def make_ambience(db: Session, loc: Location, on_tick=None) -> int:
    if not loc.ambience.strip():
        raise UserFacingError(f"{loc.name} has no room sound described yet.")
    if on_tick:
        on_tick.step = f"Room sound for {loc.name}"
    seed = random.randint(1, 2**30)
    rel = _sfx(db, f"{loc.ambience}, ambience, seamless background loop", 30.0,
               f"projects/{loc.project_id}/locations", seed, on_tick)
    a = Asset(project_id=loc.project_id, kind="ambience", path=rel,
              meta={"location_id": loc.id, "prompt": loc.ambience, "seed": seed,
                    "backend": runtime_value(db, "gen_backend")})
    db.add(a)
    db.flush()
    loc.ambience_asset_id = a.id
    db.commit()
    return a.id


def make_sfx(db: Session, line: Line, on_tick=None) -> int:
    if on_tick:
        on_tick.step = f"Sound effect: {line.text[:40]}"
    seed = random.randint(1, 2**30)
    ep = line.episode
    rel = _sfx(db, line.text.rstrip(". "), 5.0, f"projects/{ep.project_id}/ep{ep.number}/sfx", seed, on_tick)
    a = Asset(project_id=ep.project_id, kind="sfx", path=rel,
              meta={"line_id": line.id, "prompt": line.text, "seed": seed, "backend": runtime_value(db, "gen_backend")})
    db.add(a)
    db.flush()
    line.audio_asset_id = a.id
    data, sr = sf.read(storage.abs_path(rel), always_2d=False)
    line.duration = round(len(data) / sr, 3)
    db.commit()
    return a.id


def make_all(db: Session, episode: Episode, on_tick=None, progress=None, redo: bool = False) -> dict:
    """Everything missing: scene music, room sound for each place used, and the SFX lines."""
    from .locations import fill_locations, location_of

    project = episode.project
    fill_locations(db, project)
    fill_music_plan(episode)
    db.commit()
    todo_music = [int(k) for k, v in sorted((episode.music_plan or {}).items(), key=lambda kv: int(kv[0]))
                  if redo or not v.get("asset_id") or not db.get(Asset, v["asset_id"])]
    locs = {}
    for s in episode.shots:
        loc = location_of(db, s)
        if loc and loc.ambience and (redo or not loc.ambience_asset_id):
            locs[loc.id] = loc
    sfx = [ln for ln in episode.lines if ln.kind == "sfx" and (redo or not ln.audio_asset_id)]
    total = max(1, len(todo_music) + len(locs) + len(sfx))
    done = 0
    for n in todo_music:
        if progress:
            progress(done / total, f"Music for scene {n}")
        make_scene_music(db, episode, n, on_tick=on_tick)
        done += 1
    for loc in locs.values():
        if progress:
            progress(done / total, f"Room sound for {loc.name}")
        make_ambience(db, loc, on_tick)
        done += 1
    for ln in sfx:
        if progress:
            progress(done / total, f"Sound effect for shot {ln.shot_number}")
        make_sfx(db, ln, on_tick)
        done += 1
    return {"music": len(todo_music), "ambience": len(locs), "sfx": len(sfx)}


# -- mixing (used by the editor) ------------------------------------------------------------------

def _load(path: Path, sr: int) -> np.ndarray:
    data, rate = sf.read(path, dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    if rate != sr:
        idx = np.linspace(0, len(data) - 1, int(len(data) * sr / rate))
        data = np.interp(idx, np.arange(len(data)), data).astype(np.float32)
    return data


def _place(mix: np.ndarray, data: np.ndarray, start: float, length: float, sr: int, fade: float = 1.0,
           loop: bool = True) -> None:
    i0, n = int(start * sr), int(length * sr)
    if n <= 0 or len(data) == 0:
        return
    if loop and len(data) < n:
        data = np.tile(data, n // len(data) + 1)
    seg = data[:n].copy()
    f = min(len(seg) // 2, int(fade * sr))
    if f > 0:
        seg[:f] *= np.linspace(0, 1, f, dtype=np.float32)
        seg[-f:] *= np.linspace(1, 0, f, dtype=np.float32)
    end = min(len(mix), i0 + len(seg))
    mix[i0:end] += seg[: end - i0]


def music_bed(db: Session, episode: Episode, placed, out: Path, sr: int = 48000) -> Path | None:
    """One music track for the whole video: each scene's music under that scene, crossfaded."""
    plan = episode.music_plan or {}
    if not any(v.get("asset_id") for v in plan.values()):
        return None
    total = sum(p.duration for p in placed)
    mix = np.zeros(int(total * sr) + sr, dtype=np.float32)
    spans: dict[int, list[float]] = {}
    for p in placed:
        sp = spans.setdefault(p.shot.scene_number, [p.start, p.start + p.duration])
        sp[0], sp[1] = min(sp[0], p.start), max(sp[1], p.start + p.duration)
    for scene, (a, b) in spans.items():
        aid = (plan.get(str(scene)) or {}).get("asset_id")
        asset = db.get(Asset, aid) if aid else None
        if asset is None:
            continue
        _place(mix, _load(storage.abs_path(asset.path), sr), max(0.0, a - 0.75), (b - a) + 1.5, sr, fade=1.5)
    sf.write(out, np.clip(mix[: int(total * sr)], -1, 1), sr)
    return out


def effects_track(db: Session, placed, out: Path, sr: int = 48000) -> Path | None:
    """Room sound under every shot in a known place, plus the SFX lines at their shot's start."""
    from .locations import location_of

    total = sum(p.duration for p in placed)
    mix = np.zeros(int(total * sr) + sr, dtype=np.float32)
    used = False
    cache: dict[int, np.ndarray] = {}
    for p in placed:
        loc = location_of(db, p.shot)
        amb = db.get(Asset, loc.ambience_asset_id) if loc and loc.ambience_asset_id else None
        if amb is not None:
            if amb.id not in cache:
                cache[amb.id] = _load(storage.abs_path(amb.path), sr) * 0.18  # quiet: about -15 dB
            _place(mix, cache[amb.id], p.start, p.duration, sr, fade=0.4)
            used = True
        ep = getattr(p.shot, "episode", None)
        for ln in (ep.lines if ep is not None else []):
            if ln.shot_number == p.shot.number and ln.kind == "sfx" and ln.audio_asset_id:
                a = db.get(Asset, ln.audio_asset_id)
                if a:
                    _place(mix, _load(storage.abs_path(a.path), sr) * 0.6, p.start, min(p.duration, 6.0), sr,
                           fade=0.1, loop=False)
                    used = True
    if not used:
        return None
    sf.write(out, np.clip(mix[: int(total * sr)], -1, 1), sr)
    return out

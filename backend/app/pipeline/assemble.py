"""Edit everything together with FFmpeg: the 16:9 episode and the 9:16 Shorts.

For every shot:
  * its voice lines are placed one after another (the shot lasts as long as its lines)
  * animated shots play their clip, then hold on the B picture if the voice is longer
  * still shots show picture A then picture B with a slow zoom (2 pictures per shot)
  * flashback shots get a warm faded filter
Then big subtitles, title cards and optional background music are added.
"""
from __future__ import annotations

import json
import logging
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from .. import storage
from ..config import get_settings
from ..models import Asset, Episode, Line, Shot
from .backends import mock
from .generate import is_action
from .subtitles import Cue, line_cues, write_ass, write_srt
from .voice import SAMPLE_RATE

log = logging.getLogger(__name__)

LEAD = 0.2  # silence before the first line of a shot
GAP = 0.3  # silence between lines in one shot
TAIL = 0.35  # silence after the last line of a shot
MEMORY_FILTER = "colorbalance=rs=0.08:gs=0.03:bs=-0.08,eq=saturation=0.72:contrast=0.92:brightness=0.03,vignette=PI/5"
FONTS_DIR = Path(__file__).resolve().parents[2] / "fonts"


@dataclass
class Placed:
    shot: Shot
    start: float
    duration: float
    lines: list[tuple[Line, float]] = field(default_factory=list)  # (line, start time)


FADE = 0.4  # seconds of the fade through black at a "fade" cut


def _ff(args: list[str]) -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"FFmpeg failed: {r.stderr[-1500:]}")


def media_duration(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    return float(json.loads(r.stdout)["format"]["duration"])


def plan_timeline(shots: list[Shot], lines: list[Line]) -> list[Placed]:
    by_shot: dict[int, list[Line]] = {}
    for ln in lines:
        by_shot.setdefault(ln.shot_number, []).append(ln)
    t = 0.0
    placed: list[Placed] = []
    for shot in shots:
        voiced = [ln for ln in sorted(by_shot.get(shot.number, []), key=lambda x: x.order)
                  if ln.kind == "voice" and ln.audio_asset_id and ln.duration > 0]
        p = Placed(shot, t, 0.0)
        cur = LEAD if voiced else 0.0
        for i, ln in enumerate(voiced):
            p.lines.append((ln, t + cur))
            cur += ln.duration + (GAP if i < len(voiced) - 1 else 0)
        dur = cur + TAIL if voiced else 0.0
        has_sfx = any(ln.kind == "sfx" for ln in by_shot.get(shot.number, []))
        default = 1.5 if has_sfx else 2.5
        p.duration = round(max(dur, shot.min_duration or 0.0, default if not voiced else 0.0), 3)
        placed.append(p)
        t += p.duration
    return placed


def build_audio(placed: list[Placed], out: Path, db) -> float:
    total = sum(p.duration for p in placed)
    mix = np.zeros(int(total * SAMPLE_RATE) + SAMPLE_RATE, dtype=np.float32)
    for p in placed:
        for ln, start in p.lines:
            a = db.get(Asset, ln.audio_asset_id)
            data, sr = sf.read(storage.abs_path(a.path), dtype="float32", always_2d=False)
            if data.ndim > 1:
                data = data.mean(axis=1)
            if sr != SAMPLE_RATE:  # simple resample
                idx = np.linspace(0, len(data) - 1, int(len(data) * SAMPLE_RATE / sr))
                data = np.interp(idx, np.arange(len(data)), data).astype(np.float32)
            i = int(start * SAMPLE_RATE)
            mix[i:i + len(data)] += data[: len(mix) - i]
    mix = np.clip(mix[: int(total * SAMPLE_RATE)], -1, 1)
    sf.write(out, mix, SAMPLE_RATE)
    return total


def build_cues(placed: list[Placed]) -> list[Cue]:
    cues: list[Cue] = []
    for p in placed:
        for ln, start in p.lines:
            cues.extend(line_cues(ln.text, start, ln.duration, ln.words or None))
        if p.shot.overlay_text:
            style = "Title" if not p.lines else "Top"
            cues.append(Cue(p.start + 0.1, p.start + p.duration - 0.1, p.shot.overlay_text, style))
    return cues


def _visuals(db, shot: Shot, all_shots: dict[int, Shot]) -> tuple[list[Path], Path | None]:
    src = all_shots.get(shot.reuse_of, shot) if shot.reuse_of else shot
    images = [storage.abs_path(db.get(Asset, i).path) for i in (src.selected_images or []) if db.get(Asset, i)]
    clip = None
    vid_id = shot.video_asset_id or (src.video_asset_id if shot.reuse_of else None)
    if vid_id and db.get(Asset, vid_id):
        clip = storage.abs_path(db.get(Asset, vid_id).path)
    return images, clip


def camera_move(motion_prompt: str, action: bool = False) -> str:
    """Pick a CapCut-style camera move from a motion prompt (used when clips are
    made with the zoom/pan effect instead of an AI video model)."""
    m = (motion_prompt or "").lower()
    rules = [
        (("shake", "shakes", "impact", "hits", "lands", "explodes", "explosion", "slam"), "shake"),
        (("crash zoom", "snap zoom", "whip", "rushes", "dashes", "lunges"), "crash_zoom"),
        (("pull back", "pulls back", "zoom out", "zooms out", "tracks backward", "dolly out", "pulls away"), "zoom_out"),
        (("push-in", "push in", "pushes in", "zoom in", "zooms in", "dolly in", "moves closer", "closer"), "push_in"),
        (("pan left", "pans left", "slides left", "moves left"), "pan_left"),
        (("pan right", "pans right", "slides right", "moves right", "tracks"), "pan_right"),
        (("tilt up", "tilts up", "looks up", "rises"), "tilt_up"),
        (("tilt down", "tilts down", "looks down", "falls", "drops"), "tilt_down"),
    ]
    for words, move in rules:
        if any(w in m for w in words):
            return move
    return "crash_zoom" if action else "push_in"


def _still_segment(img: Path, dur: float, out: Path, W: int, H: int, fps: int, zoom_in: bool, extra: str,
                   move: str | None = None) -> None:
    frames = max(1, int(round(dur * fps)))
    f = frames
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if move is None:  # gentle zoom for normal stills
        z = f"min(1+0.10*on/{f},1.10)" if zoom_in else f"max(1.10-0.10*on/{f},1.0)"
        x, y = cx, cy
    elif move == "push_in":
        z, x, y = f"min(1+0.22*on/{f},1.22)", cx, cy
    elif move == "crash_zoom":  # fast zoom in the first quarter, then hold (anime "snap zoom")
        z, x, y = f"min(1+0.35*on/({f}*0.25+1),1.35)", cx, cy
    elif move == "shake":  # impact shake that settles down
        z = "1.12"
        x = f"{cx}+18*sin(on*2.3)*max(0,1-on/({f}*0.6+1))"
        y = f"{cy}+12*cos(on*3.1)*max(0,1-on/({f}*0.6+1))"
    elif move == "zoom_out":
        z, x, y = f"max(1.22-0.22*on/{f},1.0)", cx, cy
    elif move in ("pan_left", "pan_right"):
        z = "1.18"
        x = f"(iw-iw/zoom)*(1-on/{f})" if move == "pan_left" else f"(iw-iw/zoom)*on/{f}"
        y = cy
    else:  # tilt_up / tilt_down
        z = "1.18"
        x = cx
        y = f"(ih-ih/zoom)*(1-on/{f})" if move == "tilt_up" else f"(ih-ih/zoom)*on/{f}"
    vf = (f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
          f"zoompan=z='{z}':d={frames}:x='{x}':y='{y}':s={W}x{H}:fps={fps},"
          f"setsar=1{extra},format=yuv420p")
    _ff(["-i", str(img), "-vf", vf, "-frames:v", str(frames), "-r", str(fps), "-c:v", "libx264",
         "-preset", "veryfast", "-crf", "18", "-an", str(out)])


def _fps(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        num, den = r.stdout.strip().split("/")
        return float(num) / float(den)
    except (ValueError, ZeroDivisionError):
        return 0.0


def smooth_clip(clip: Path, fps: int) -> Path:
    """Wan makes 16 fps clips; make the in-between frames (motion-compensated, free, on the CPU) so the
    motion is smooth at the video's frame rate. Done once per clip and kept next to it."""
    out = clip.with_name(f"{clip.stem}.smooth{fps}.mp4")
    if out.exists() and out.stat().st_mtime >= clip.stat().st_mtime:
        return out
    src = _fps(clip)
    if not src or src >= fps - 1:
        return clip
    try:
        _ff(["-i", str(clip), "-vf", f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-an", str(out)])
        return out
    except Exception as e:  # noqa: BLE001  (a failed smoothing never stops the episode)
        log.warning("Could not smooth %s: %s", clip.name, e)
        return clip


def _clip_segment(clip: Path, dur: float, out: Path, W: int, H: int, fps: int, extra: str,
                  speed: float = 1.0) -> None:
    pre = f"setpts=PTS/{speed:.3f}," if abs(speed - 1.0) > 0.01 else ""
    vf = (f"{pre}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={fps}{extra},"
          "format=yuv420p")
    _ff(["-i", str(clip), "-t", f"{dur:.3f}", "-vf", vf, "-r", str(fps), "-c:v", "libx264",
         "-preset", "veryfast", "-crf", "18", "-an", str(out)])


def render_segments(db, placed: list[Placed], all_shots: dict[int, Shot], work: Path, W: int, H: int, fps: int,
                    progress=None) -> list[Path]:
    from ..runtime import runtime_value

    smooth = str(runtime_value(db, "smooth_motion")).lower() in ("true", "1", "yes", "on")
    if smooth:  # smooth every calm clip first, several at once (each one uses one CPU core)
        import os
        from concurrent.futures import ThreadPoolExecutor

        todo = set()
        for p in placed:
            _, clip = _visuals(db, p.shot, all_shots)
            if clip and not is_action(p.shot):
                todo.add(clip)
        if todo:
            if progress:
                progress(0.0, f"Smoothing the motion of {len(todo)} clips (once per clip)")
            with ThreadPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) - 1)) as ex:
                list(ex.map(lambda c: smooth_clip(c, fps), todo))
    segs: list[Path] = []
    for n, p in enumerate(placed):
        shot = p.shot
        extra = "," + MEMORY_FILTER if shot.memory else ""
        images, clip = _visuals(db, shot, all_shots)
        if not images and not clip:
            ph = work / f"placeholder_{shot.number}.png"
            mock.mock_image(shot.prompt or shot.quote, [], W, H, ph, label=f"Shot {shot.number} (no picture yet)")
            images = [ph]
        parts: list[tuple[str, Path, float]] = []
        remaining = p.duration
        action = is_action(shot)
        speed = 1.0
        if clip:  # every shot with a clip plays it (also "Still" shots, which get gentle motion)
            clip_len = media_duration(clip)
            if action and clip_len > remaining:
                # Fights feel faster and sharper when the whole move plays a bit quicker (up to 2x)
                speed = min(2.0, clip_len / remaining)
                clip_len = clip_len / speed
            use = min(clip_len, remaining)
            parts.append(("clip", clip, use))
            remaining -= use
            if remaining > 0.05:
                parts.append(("still", images[-1] if images else clip, remaining))
        else:
            pics = images[:2] if (remaining >= 3.5 or (action and shot.end_prompt)) else images[:1]
            kind = "move" if shot.animate or action else "still"  # no clip: camera move effect
            for i, img in enumerate(pics):
                d = remaining / len(pics)
                parts.append((kind, img, d))
        # Director's cuts: a short fade through black into a shot marked "fade" (scene changes), and
        # out of the shot before it. The shot keeps its length, so voices stay in sync.
        fade_in = n > 0 and (shot.transition or "") == "fade"
        fade_out = n + 1 < len(placed) and (placed[n + 1].shot.transition or "") == "fade"
        base_extra = extra
        for i, (kind, src, d) in enumerate(parts):
            out = work / f"seg_{n:04d}_{i}.mp4"
            fd = min(FADE, d / 3)
            extra = base_extra
            if fade_in and i == 0:
                extra += f",fade=t=in:st=0:d={fd:.2f}"
            if fade_out and i == len(parts) - 1:
                extra += f",fade=t=out:st={max(0.0, d - fd):.2f}:d={fd:.2f}"
            if kind == "clip" or src.suffix.lower() == ".mp4":
                if kind == "still":  # hold the last frame of the clip
                    last = work / f"last_{n}.png"
                    _ff(["-sseof", "-0.1", "-i", str(src), "-frames:v", "1", "-update", "1", str(last)])
                    _still_segment(last, d, out, W, H, fps, True, extra)
                else:
                    if smooth and not action:  # fights stay crisp; calm shots get smooth in-between frames
                        src = smooth_clip(src, fps)
                    _clip_segment(src, d, out, W, H, fps, extra, speed=speed)
            elif kind == "move":
                move = camera_move(shot.motion_prompt)
                if action:  # punchy moves for fights: snap zoom on the start pose, impact shake on the end
                    move = "crash_zoom" if i == 0 and len(parts) > 1 else ("shake" if len(parts) > 1 else
                                                                           camera_move(shot.motion_prompt, True))
                _still_segment(src, d, out, W, H, fps, True, extra, move=move)
            else:
                _still_segment(src, d, out, W, H, fps, (n + i) % 2 == 0, extra)
            segs.append(out)
        if progress:
            progress((n + 1) / len(placed), f"Edited shot {shot.number}")
    return segs


def concat(segs: list[Path], out: Path) -> None:
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{s.as_posix()}'\n" for s in segs))
    _ff(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])


def _sub_filter(ass: Path) -> str:
    path = ass.as_posix().replace(":", "\\:").replace("'", "\\'")
    fonts = FONTS_DIR.as_posix().replace(":", "\\:")
    return f"subtitles='{path}':fontsdir='{fonts}'"


def audio_chain(music: bool, total: float, voice_in: str = "1:a", music_in: str = "2:a",
                fx_in: str | None = None) -> str:
    """Voice clean-up, music that ducks under speech, room sound and effects, and YouTube loudness
    (-14 LUFS)."""
    f = (f"[{voice_in}]highpass=f=70,acompressor=threshold=-20dB:ratio=3:attack=5:release=80:makeup=2[vc];")
    if music:
        fade_start = max(0.0, total - 2)
        f += (f"[vc]asplit=2[vk][vs];[{music_in}]volume=-12dB,afade=t=in:d=1,"
              f"afade=t=out:st={fade_start:.2f}:d=2[m];"
              "[m][vs]sidechaincompress=threshold=0.03:ratio=8:attack=15:release=350[md];"
              "[vk][md]amix=inputs=2:duration=first:normalize=0")
    else:
        f += "[vc]anull"
    if fx_in:
        f += f"[vm];[vm][{fx_in}]amix=inputs=2:duration=first:normalize=0"
    return f + ",loudnorm=I=-14:TP=-1.5:LRA=11[aout]"


def finalize(video: Path, audio: Path, ass: Path, out: Path, music: Path | None, total: float,
             portrait_from_landscape: bool = False, fx: Path | None = None) -> None:
    W, H = 1080, 1920
    vchain = ""
    if portrait_from_landscape:
        vchain = (f"split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                  f"boxblur=24:2,eq=brightness=-0.12[bg];[b]crop=ih*1.05:ih,scale={W}:-2[fg];"
                  f"[bg][fg]overlay=0:(H-h)/2,")
    inputs = ["-i", str(video), "-i", str(audio)]
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
    if fx:
        inputs += ["-i", str(fx)]
    fx_in = f"{3 if music else 2}:a" if fx else None
    filters = f"[0:v]{vchain}{_sub_filter(ass)},format=yuv420p[v];" + audio_chain(bool(music), total, fx_in=fx_in)
    _ff([*inputs, "-filter_complex", filters, "-map", "[v]", "-map", "[aout]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out)])


def _lines_for(db, episode: Episode, wanted: set[int], lang: str) -> list:
    """The episode's lines in one language (dubbed lines stand in for the English ones)."""
    lines = [ln for ln in episode.lines if ln.shot_number in wanted]
    if lang == "en":
        return lines
    from ..models import LineDub
    from .dub import DubLine

    dubs = {d.line_id: d for d in db.query(LineDub).filter(LineDub.lang == lang,
                                                           LineDub.line_id.in_([ln.id for ln in lines]))}
    out = []
    for ln in lines:
        d = dubs.get(ln.id)
        if ln.kind != "voice":
            out.append(ln)
            continue
        if not d or not d.audio_asset_id:
            raise ValueError(f"The {lang} voice is missing for shot {ln.shot_number}. Make the {lang} voices first.")
        out.append(DubLine(ln.id, ln.shot_number, ln.order, ln.speaker, ln.kind, d.text, d.duration,
                           d.audio_asset_id, []))
    return out


def _music_path(db, episode: Episode) -> Path | None:
    if episode.music_asset_id and db.get(Asset, episode.music_asset_id):
        return storage.abs_path(db.get(Asset, episode.music_asset_id).path)
    return None


def _music_and_fx(db, episode: Episode, placed, work: Path) -> tuple[Path | None, Path | None]:
    """Scene music (or the one uploaded track) and the room sound / effects track for this timeline."""
    from .sound import effects_track, music_bed

    music = music_bed(db, episode, placed, work / "music.wav") or _music_path(db, episode)
    fx = effects_track(db, placed, work / "fx.wav")
    return music, fx


def _fit(data: np.ndarray, slot: float, work: Path, key: str) -> np.ndarray:
    """Make a dubbed line fit the time the English line had: speed it up a little (at most 1.3x,
    pitch kept), then cut with a short fade if it is still too long."""
    need = len(data) / SAMPLE_RATE
    if need > slot + 0.05 and slot > 0.3:
        tempo = min(1.3, need / slot)
        src, dst = work / f"{key}_in.wav", work / f"{key}_out.wav"
        sf.write(src, data, SAMPLE_RATE)
        _ff(["-i", str(src), "-filter:a", f"atempo={tempo:.3f}", "-ar", str(SAMPLE_RATE), "-ac", "1", str(dst)])
        data, _ = sf.read(dst, dtype="float32", always_2d=False)
    max_len = int(slot * SAMPLE_RATE)
    if len(data) > max_len > 0:
        data = data[:max_len].copy()
        n = min(len(data), int(0.08 * SAMPLE_RATE))
        data[-n:] *= np.linspace(1, 0, n, dtype=np.float32)
    return data


def render_dub_track(db, episode: Episode, shot_numbers: list[int], lang: str, out_rel_folder: str,
                     name: str) -> dict:
    """Audio only, same length and timing as the English video, for YouTube's dubbed audio tracks."""
    all_shots = {sh.number: sh for sh in episode.shots}
    shots = [all_shots[n] for n in shot_numbers if n in all_shots]
    wanted = set(shot_numbers)
    en_lines = [ln for ln in episode.lines if ln.shot_number in wanted]
    if any(ln.kind == "voice" and not ln.audio_asset_id for ln in en_lines):
        raise ValueError("Make the English voices first: the dubbed track follows the English video's timing.")
    placed = plan_timeline(shots, en_lines)
    dubbed = {d.id: d for d in _lines_for(db, episode, wanted, lang) if getattr(d, "kind", "") == "voice"}
    total = sum(p.duration for p in placed)
    mix = np.zeros(int(total * SAMPLE_RATE) + SAMPLE_RATE, dtype=np.float32)
    s = get_settings()
    with tempfile.TemporaryDirectory(dir=s.data_dir) as tmp:
        work = Path(tmp)
        starts = [(st, p) for p in placed for _, st in p.lines]
        for p in placed:
            for k, (ln, start) in enumerate(p.lines):
                d = dubbed.get(ln.id)
                if not d:
                    continue
                later = [st for st, _ in starts if st > start + 1e-6]
                slot = (min(later) if later else total) - start - 0.05
                a = db.get(Asset, d.audio_asset_id)
                data, sr = sf.read(storage.abs_path(a.path), dtype="float32", always_2d=False)
                if data.ndim > 1:
                    data = data.mean(axis=1)
                data = _fit(data, slot, work, f"l{ln.id}")
                i = int(start * SAMPLE_RATE)
                mix[i:i + len(data)] += data[: len(mix) - i]
        voice = work / "voice.wav"
        sf.write(voice, np.clip(mix[: int(total * SAMPLE_RATE)], -1, 1), SAMPLE_RATE)
        music, fx = _music_and_fx(db, episode, placed, work)
        rel, out = storage.new_path(out_rel_folder, ".m4a", name)
        inputs = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-i", str(voice)]
        if music:
            inputs += ["-stream_loop", "-1", "-i", str(music)]
        if fx:
            inputs += ["-i", str(fx)]
        fx_in = f"{3 if music else 2}:a" if fx else None
        _ff([*inputs, "-filter_complex", audio_chain(bool(music), total, fx_in=fx_in), "-map", "[aout]", "-t", f"{total:.3f}",
             "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(out)])
    return {"audio": rel, "duration": round(total, 2), "lang": lang}


def render(db, episode: Episode, shot_numbers: list[int], out_rel_folder: str, name: str,
           portrait: bool = False, end_text: str = "", progress=None, lang: str = "en") -> dict:
    s = get_settings()
    all_shots = {sh.number: sh for sh in episode.shots}
    shots = [all_shots[n] for n in shot_numbers if n in all_shots]
    if not shots:
        raise ValueError("No shots to render")
    wanted = set(shot_numbers)
    lines = _lines_for(db, episode, wanted, lang)
    missing_voice = [ln.shot_number for ln in lines if ln.kind == "voice" and not ln.audio_asset_id]
    if missing_voice:
        raise ValueError(f"Voice is missing for shots {sorted(set(missing_voice))}. Run 'Make voices' first.")
    placed = plan_timeline(shots, lines)
    if portrait and end_text:
        end_shot = all_shots.get(max(all_shots)) if all_shots else shots[-1]
        fake = Shot(number=end_shot.number, prompt=end_shot.prompt, selected_images=end_shot.selected_images,
                    overlay_text=end_text, min_duration=3.0)
        start = sum(p.duration for p in placed)
        placed.append(Placed(fake, start, 3.0))

    W, H, fps = s.out_width, s.out_height, s.out_fps
    with tempfile.TemporaryDirectory(dir=s.data_dir) as tmp:
        work = Path(tmp)
        segs = render_segments(db, placed, all_shots, work, W, H, fps,
                               progress=(lambda f, m: progress(0.05 + 0.75 * f, m)) if progress else None)
        video = work / "video.mp4"
        concat(segs, video)
        audio = work / "voice.wav"
        total = build_audio(placed, audio, db)
        cues = build_cues(placed)
        ass = work / "subs.ass"
        from .dub import LANGUAGES

        font = LANGUAGES.get(lang, LANGUAGES["en"])[2]
        if portrait:
            write_ass(cues, ass, 1080, 1920, font=font)
        else:
            write_ass(cues, ass, W, H, font=font)
        music, fx = _music_and_fx(db, episode, placed, work)
        if progress:
            progress(0.85, "Adding voice, music, sound and subtitles")
        rel, out = storage.new_path(out_rel_folder, ".mp4", name)
        finalize(video, audio, ass, out, music, total, portrait_from_landscape=portrait, fx=fx)
        srt_rel, srt = storage.new_path(out_rel_folder, ".srt", name)
        write_srt(cues, srt)
    chapters = []
    last_scene = None
    for p in placed:
        if p.shot.scene_number != last_scene and p.shot.scene_title:
            m, sec = divmod(int(p.start), 60)
            chapters.append(f"{m}:{sec:02d} {p.shot.scene_title}")
            last_scene = p.shot.scene_number
    return {"video": rel, "srt": srt_rel, "duration": round(total, 2), "chapters": chapters, "lang": lang}

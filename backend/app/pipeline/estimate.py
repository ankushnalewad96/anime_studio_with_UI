"""Rough GPU time and cost for making shots, so you see the price before pressing the button.

The minutes below are estimates for a RunPod RTX PRO 4500 (32 GB). Real times show in the Jobs
panel; change the numbers here if yours differ a lot.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import Episode
from ..runtime import runtime_value

PICTURE_MIN = {"qwen": 1.0, "qwen_fast": 0.3, "klein4b": 0.0}  # klein runs on your PC: no pod time
CLIP_MIN = {  # one take of one 5-second clip
    "480": {"full": 7.0, "hybrid": 3.0, "fast": 1.0, "5b": 4.0},
    "720": {"full": 20.0, "hybrid": 8.0, "fast": 2.5, "5b": 4.0},
}
TRAIN_MIN = 16 * 1.0 + 75.0  # training pictures + training, once per character
VOICE_LINE_MIN = 0.05
LIPSYNC_MIN = 4.0      # one talking shot (Wan 2.2 S2V, 20 steps)
SOUND_SCENE_MIN = 1.0  # one scene's music, or one room sound / effect
PLATE_MIN = 1.0        # one location picture
CHECK_EXTRA = 1.15  # remakes after failed checks


def estimate(db: Session, ep: Episode, numbers: list[int], redo_images: bool = False, animate: bool = True) -> dict:
    from .dub import voice_server
    from .faces import ready
    from .generate import (_truthy, clip_hd, clip_mode, clip_takes, has_placeholder_images, image_model,
                           is_action, resolve_refs, shot_seconds, talking_line, video_model)

    shots = [s for s in ep.shots if s.number in numbers]
    imodel = image_model(db)
    pics = sum(2 for s in shots if not s.reuse_of and (redo_images or not s.selected_images
                                                       or has_placeholder_images(db, s)))
    pic_min = pics * PICTURE_MIN.get(imodel, 1.0) * CHECK_EXTRA

    clip_min, clips, lips, longer = 0.0, 0, 0, 0
    if animate and clip_mode(db) == "ai":
        size = "720" if clip_hd(db) else "480"
        vm = video_model(db)
        takes = clip_takes(db)
        extend = _truthy(runtime_value(db, "extend_clips"))
        lipsync = _truthy(runtime_value(db, "auto_lipsync"))
        for s in shots:
            if s.video_asset_id and not (redo_images or not s.selected_images):
                continue
            if lipsync and talking_line(db, s) is not None:
                clip_min += LIPSYNC_MIN
                lips += 1
                continue
            mode = "5b" if vm == "5b" else ("fast" if vm == "14b_fast" else
                                            "full" if vm == "14b" or is_action(s) else "hybrid")
            parts = 2 if extend and not s.end_prompt and shot_seconds(s) > 6.0 else 1
            clip_min += CLIP_MIN[size][mode] * takes * CHECK_EXTRA * parts
            clips += 1
            longer += parts - 1

    from .locations import location_of

    places = {loc.id: loc for s in shots if (loc := location_of(db, s)) is not None}
    plate_min = PLATE_MIN * sum(1 for loc in places.values() if not loc.plate_asset_id)
    sound_min = 0.0
    if _truthy(runtime_value(db, "auto_sound")):
        scenes_ = {s.scene_number for s in shots}
        plan = ep.music_plan or {}
        sound_min = SOUND_SCENE_MIN * (sum(1 for n in scenes_ if not (plan.get(str(n)) or {}).get("asset_id"))
                                       + sum(1 for loc in places.values() if not loc.ambience_asset_id)
                                       + sum(1 for ln in ep.lines if ln.kind == "sfx" and not ln.audio_asset_id
                                             and ln.shot_number in set(numbers)))

    train_min, train_chars = 0.0, []
    if voice_server(db)[0] and imodel.startswith("qwen") and _truthy(runtime_value(db, "auto_train")):
        seen = set()
        for s in shots:
            try:
                for c in resolve_refs(db, ep.project, s.refs or []):
                    if c.id not in seen and c.master_asset_id and not ready(c):
                        seen.add(c.id)
                        train_chars.append(c.name)
            except Exception:  # noqa: BLE001
                pass
        train_min = TRAIN_MIN * len(train_chars)

    lines = [ln for ln in ep.lines if ln.shot_number in set(numbers) and ln.kind == "voice"]
    langs = 1 + len([x for x in (ep.project.languages or []) if x != "en"])
    voice_min = len(lines) * VOICE_LINE_MIN * langs if voice_server(db)[0] else 0.0

    total = pic_min + clip_min + train_min + voice_min + plate_min + sound_min
    price = float(runtime_value(db, "gpu_price_per_hour") or 0)
    return {
        "pictures": pics, "clips": clips, "longer_clips": longer, "lipsync": lips, "train_faces": train_chars,
        "voice_lines": len(lines) * langs,
        "minutes": {"pictures": round(pic_min), "clips": round(clip_min), "faces": round(train_min),
                    "voices": round(voice_min), "places": round(plate_min), "sound": round(sound_min)},
        "hours": round(total / 60, 1), "cost": round(total / 60 * price, 2), "price_per_hour": price,
    }

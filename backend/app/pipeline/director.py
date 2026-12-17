"""The director pass: decides how every shot is filmed, the way a human director would.

For each shot it picks:
  framing     - how close the camera is (wide, medium, close-up ...)
  camera      - how the camera moves in the AI clip (push in, pan, orbit ...)
  hold        - how long a shot with no voice stays on screen (seconds)
  transition  - "cut" (straight cut) or "fade" (short fade through black, used when the scene changes)
and gives the reason in plain words. It runs on the computer in a blink (no GPU, no cost).

Rules (simple film grammar):
  * a new scene or a new place opens with a wide "establishing" shot, so viewers know where they are
  * a character speaking on screen gets a close-up; strong feelings get a close-up too
  * fights get a medium shot (the whole move fits in the frame) and a handheld camera
  * never three shots in a row with the same framing or the same camera move (it looks boring)
  * shots with no voice stay on screen long enough: wider pictures and on-screen text need more time
  * scene changes and flashback starts/ends fade through black; everything else is a straight cut
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from ..models import Episode, Shot

FRAMINGS = {
    "wide": "Wide establishing shot",
    "medium": "Medium shot",
    "close-up": "Close-up",
    "extreme close-up": "Extreme close-up",
    "over-the-shoulder": "Over-the-shoulder shot",
}
TRANSITIONS = ("cut", "fade")
FADE_SECONDS = 0.4

_FRAMING_WORDS = [
    ("extreme close-up", r"extreme close-?up|macro"),
    ("close-up", r"close-?up|portrait|head and shoulders"),
    ("over-the-shoulder", r"over[- ]the[- ]shoulder"),
    ("wide", r"\bwide\b|establishing|long shot|aerial|bird'?s[- ]eye|small in the frame|crowd"),
    ("medium", r"medium|waist[- ]up|mid[- ]shot|full body|full shot"),
]
_STRONG_FEELING = re.compile(r"tear|cry|cries|sob|shock|gasp|scream|angry|furious|whisper|trembl|heartbr|realis",
                             re.I)
# A different move when the same one would play three times in a row
_CAMERA_ALT = {"push_in": "static", "static": "pan_right", "pan_right": "pan_left", "pan_left": "push_in",
               "tracking": "static", "pull_back": "pan_left", "handheld": "tracking", "orbit": "push_in",
               "dolly_zoom": "push_in", "crane_up": "static", "tilt_up": "static"}
_FRAMING_ALT = {"medium": "close-up", "close-up": "medium", "wide": "medium", "extreme close-up": "medium",
                "over-the-shoulder": "medium"}


@dataclass
class Plan:
    shot_id: int
    number: int
    scene: int
    framing: str
    camera: str
    hold: float
    transition: str
    reason: str
    # what the shot has now, so the review screen can show "now -> suggested"
    now_framing: str = ""
    now_camera: str = ""
    now_hold: float = 0.0
    now_transition: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def framing_in(prompt: str) -> str:
    """The framing the prompt already asks for ("" = none)."""
    for name, rx in _FRAMING_WORDS:
        if re.search(rx, prompt or "", re.I):
            return name
    return ""


def _place(shot: Shot) -> str:
    return "" if (shot.location or "-") == "-" else shot.location


def _voice_lines(ep: Episode, shot: Shot) -> list:
    return [ln for ln in ep.lines if ln.shot_number == shot.number and ln.kind == "voice"]


def _narrator(ep: Episode) -> str:
    from collections import Counter

    counts = Counter(ln.speaker for ln in ep.lines if ln.kind == "voice" and ln.speaker)
    return counts.most_common(1)[0][0] if counts else ""


def _on_screen_speaker(ep: Episode, shot: Shot, narrator: str) -> bool:
    return any(ln.speaker and ln.speaker != narrator for ln in _voice_lines(ep, shot)) and bool(shot.refs)


def plan_episode(ep: Episode) -> list[Plan]:
    from .generate import auto_camera, is_action

    narrator = _narrator(ep)
    plans: list[Plan] = []
    prev: Shot | None = None
    seen_places: set[str] = set()
    for shot in sorted(ep.shots, key=lambda s: s.number):
        reasons: list[str] = []
        action = is_action(shot)
        lines = _voice_lines(ep, shot)
        feeling = " ".join([ln.emotion or "" for ln in lines] + [shot.prompt or ""])
        new_scene = prev is None or shot.scene_number != prev.scene_number
        if new_scene:
            seen_places = set()
        place = _place(shot)
        new_place = bool(place) and place not in seen_places and bool(seen_places)  # first time here this scene
        if place:
            seen_places.add(place)

        asked = framing_in(shot.prompt)
        if asked:
            framing = asked
            reasons.append("the script already says how close the camera is")
        elif action:
            framing = "medium"
            reasons.append("fight: the whole move must fit in the frame")
        elif new_scene or new_place:
            framing = "wide"
            reasons.append("new scene: show the place first" if new_scene else "new place: show it first")
        elif _on_screen_speaker(ep, shot, narrator):
            framing = "close-up"
            reasons.append("someone talks on screen: see their face")
        elif _STRONG_FEELING.search(feeling):
            framing = "close-up"
            reasons.append("a strong feeling: get close")
        elif not shot.refs:
            framing = "wide"
            reasons.append("no people in the shot: show the place")
        else:
            framing = "medium"
            reasons.append("normal story moment")
        # Variety: not three in a row with the same framing (unless the script asked for it)
        if not asked and len(plans) >= 2 and plans[-1].framing == plans[-2].framing == framing:
            framing = _FRAMING_ALT.get(framing, "medium")
            reasons.append("changed so three shots in a row don't look the same")

        if shot.camera:
            camera = shot.camera
            reasons.append("camera move you chose is kept")
        else:
            camera = auto_camera(f"{FRAMINGS[framing]}, {shot.prompt}", action)
            if not lines and framing == "wide" and not action:
                camera = "pan_right" if shot.number % 2 else "pull_back"
            if len(plans) >= 2 and plans[-1].camera == plans[-2].camera == camera:
                camera = _CAMERA_ALT.get(camera, "static")

        # Pacing for shots without voice (voiced shots last as long as their lines)
        hold = 0.0
        if not lines:
            words = len((shot.overlay_text or "").split())
            hold = 1.6 if action else (3.2 if framing == "wide" else 2.5)
            if words:
                hold = max(hold, round(1.5 + words / 3.0, 1))  # time to read the text
                reasons.append("time to read the text on screen")
        hold = max(hold, 0.0)

        fade = prev is not None and (new_scene or bool(shot.memory) != bool(prev.memory))
        transition = "fade" if fade else "cut"
        if fade:
            reasons.append("fade through black: " + ("scene change" if new_scene else "flashback starts or ends"))

        plans.append(Plan(
            shot_id=shot.id, number=shot.number, scene=shot.scene_number, framing=framing, camera=camera,
            hold=hold, transition=transition, reason="; ".join(reasons),
            now_framing=asked, now_camera=shot.camera or "", now_hold=float(shot.min_duration or 0.0),
            now_transition=shot.transition or "cut"))
        prev = shot
    return plans


def apply_plan(ep: Episode, choices: list[dict]) -> int:
    """Write the chosen framing / camera / hold / transition into the shots. Returns how many changed.
    The framing goes at the front of the picture prompt, so new pictures use it (old pictures stay)."""
    by_id = {s.id: s for s in ep.shots}
    changed = 0
    for ch in choices:
        shot = by_id.get(int(ch.get("shot_id", 0)))
        if shot is None:
            continue
        before = (shot.prompt, shot.camera, shot.min_duration, shot.transition)
        framing = ch.get("framing") or ""
        if framing in FRAMINGS and framing_in(shot.prompt) != framing:
            body = shot.prompt or ""
            for _, rx in _FRAMING_WORDS:  # drop an old framing phrase at the very start
                body = re.sub(rf"^\s*(?:a\s+)?(?:{rx})[^,.]*[,.]\s*", "", body, flags=re.I)
            shot.prompt = f"{FRAMINGS[framing]}, {body}".strip().rstrip(",")
        cam = ch.get("camera")
        if cam is not None:
            shot.camera = cam
        if ch.get("hold") is not None:
            shot.min_duration = max(0.0, min(15.0, float(ch["hold"])))
        if ch.get("transition") in TRANSITIONS:
            shot.transition = ch["transition"]
        if (shot.prompt, shot.camera, shot.min_duration, shot.transition) != before:
            changed += 1
    ep.directed = True
    return changed


def auto_direct(ep: Episode) -> int:
    """Used by the one-click button the first time: apply the director's plan to every shot."""
    return apply_plan(ep, [p.as_dict() for p in plan_episode(ep)])

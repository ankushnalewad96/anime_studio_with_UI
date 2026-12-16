"""Voices with emotion and dubbed languages, made on the voice server (voice_server/ in the repo).

English and Mandarin use Qwen3-TTS (Apache 2.0) preset voices with an acting note per line.
Hindi, Tamil, Telugu and Bengali use Indic Parler-TTS (Apache 2.0) named voices.
Translations come from Qwen3 8B (Apache 2.0) on the same server and can be edited by hand.
Without a voice server, English falls back to Kokoro on the CPU.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

import numpy as np
import requests
import soundfile as sf
from sqlalchemy.orm import Session

from ..errors import UserFacingError
from ..models import Speaker
from ..runtime import runtime_value

LANGUAGES = {
    # code: (name, engine, subtitle font)
    "en": ("English", "qwen", "Poppins ExtraBold"),
    "zh": ("Mandarin Chinese", "qwen", "Noto Sans CJK SC"),
    "hi": ("Hindi", "indic", "Noto Sans Devanagari"),
    "ta": ("Tamil", "indic", "Noto Sans Tamil"),
    "te": ("Telugu", "indic", "Noto Sans Telugu"),
    "bn": ("Bengali", "indic", "Noto Sans Bengali"),
}
DUB_LANGUAGES = [k for k in LANGUAGES if k != "en"]

# Voices each engine offers. Qwen3-TTS presets (any of them can speak any supported language).
QWEN_SPEAKERS = {
    "Aiden": "male", "Ryan": "male", "Uncle_Fu": "male", "Dylan": "male", "Eric": "male",
    "Serena": "female", "Vivian": "female", "Ono_Anna": "female", "Sohee": "female",
}
# Indic Parler-TTS named voices per language ("" = a described voice of the speaker's gender).
INDIC_SPEAKERS = {
    "hi": {"Rohit": "male", "Aman": "male", "Divya": "female", "Rani": "female"},
    "ta": {"Jaya": "female", "Kavitha": "female"},
    "te": {"Prakash": "male", "Kiran": "male", "Lalitha": "female"},
    "bn": {"Arjun": "male", "Tapan": "male", "Arnav": "male", "Aditi": "female", "Rashmi": "female", "Riya": "female"},
}

GENDERS = {"Yuto": "male", "Ayane": "female", "Mio": "female", "Shun": "male", "Boss": "male"}
# Starting voices for the series' speakers (change them on the series page).
DEFAULTS = {
    "en": {"Yuto": "Aiden", "Ayane": "Serena", "Mio": "Vivian", "Shun": "Ryan", "Boss": "Uncle_Fu"},
    "zh": {"Yuto": "Dylan", "Ayane": "Serena", "Mio": "Vivian", "Shun": "Eric", "Boss": "Uncle_Fu"},
    "hi": {"Yuto": "Rohit", "Ayane": "Divya", "Mio": "Rani", "Shun": "Aman", "Boss": ""},
    "ta": {"Yuto": "", "Ayane": "Jaya", "Mio": "Kavitha", "Shun": "", "Boss": ""},
    "te": {"Yuto": "Prakash", "Ayane": "Lalitha", "Mio": "", "Shun": "Kiran", "Boss": ""},
    "bn": {"Yuto": "Arjun", "Ayane": "Aditi", "Mio": "Riya", "Shun": "Arnav", "Boss": "Tapan"},
}


def gender_of(sp: Speaker | None, name: str) -> str:
    if sp is not None and sp.gender:
        return sp.gender
    return GENDERS.get(name, "male")


def voice_for(sp: Speaker | None, name: str, lang: str) -> dict:
    """{"engine", "speaker", "gender"} for one speaker in one language."""
    engine = LANGUAGES.get(lang, ("", "qwen", ""))[1]
    chosen = dict(((sp.voices or {}) if sp is not None else {}).get(lang) or {})
    gender = gender_of(sp, name)
    if "speaker" not in chosen:
        default = DEFAULTS.get(lang, {}).get(name)
        if default is None:  # a speaker we don't know: first voice of the right gender
            pool = QWEN_SPEAKERS if engine == "qwen" else INDIC_SPEAKERS.get(lang, {})
            default = next((v for v, g in pool.items() if g == gender), "")
        chosen["speaker"] = default
    chosen.setdefault("engine", engine)
    chosen["gender"] = gender
    return chosen


def voice_server(db: Session) -> tuple[str, str]:
    url = str(runtime_value(db, "voice_url") or "").strip().rstrip("/")
    return url, str(runtime_value(db, "voice_password") or "")


def _headers(password: str) -> dict:
    return {"Authorization": f"Bearer {password}"} if password else {}


def _call(db: Session, method: str, path: str, timeout: int = 900, **kw) -> requests.Response:
    url, pw = voice_server(db)
    if not url:
        raise UserFacingError("No voice server is set. Put its address on the Settings page (Voices and languages).")
    try:
        r = requests.request(method, f"{url}{path}", headers=_headers(pw), timeout=timeout, **kw)
    except (requests.ConnectionError, requests.Timeout) as e:
        raise UserFacingError(
            f"Can't reach the voice server at {url}. Start it on the pod (paste the setup line again in the "
            "Jupyter terminal) and check the address on the Settings page.") from e
    if r.status_code in (401, 403):
        raise UserFacingError("The voice server asks for a password. Type it on the Settings page (Voices and languages).")
    if not r.ok:
        raise UserFacingError(f"The voice server failed: {r.status_code} {r.text[:300]}")
    return r


def health(db: Session) -> dict:
    return _call(db, "GET", "/health", timeout=10).json()


def free_comfyui(db: Session) -> None:
    """Ask ComfyUI on the GPU pod to unload its models, so the voice models have room."""
    from .generate import comfy_client, server_urls

    for url in server_urls(db, "video"):
        try:
            c = comfy_client(db, url)
            requests.post(f"{c.base}/free", json={"unload_models": True, "free_memory": True},
                          headers=c.headers, timeout=10)
        except Exception:  # noqa: BLE001 - only a memory hint
            pass


def tts(db: Session, text: str, lang: str, voice: dict, emotion: str, seed: int = 1234) -> tuple[np.ndarray, int]:
    r = _call(db, "POST", "/tts", json={
        "engine": voice.get("engine", "qwen"), "text": text, "language": lang, "speaker": voice.get("speaker", ""),
        "instruct": emotion, "gender": voice.get("gender", ""), "seed": seed})
    audio, sr = sf.read(io.BytesIO(r.content), dtype="float32", always_2d=False)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return audio, sr


def translate(db: Session, lines: list[dict], target: str, context: str) -> list[dict]:
    return _call(db, "POST", "/translate", timeout=3600,
                 json={"lines": lines, "target": target, "source": "en", "context": context}).json()["lines"]


@dataclass
class DubLine:
    """Stand-in for a Line in another language, so the editor can render it the same way."""
    id: int
    shot_number: int
    order: int
    speaker: str
    kind: str
    text: str
    duration: float
    audio_asset_id: int | None
    words: list = field(default_factory=list)

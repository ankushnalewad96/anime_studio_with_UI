"""Text to speech with Kokoro (82M, Apache 2.0) and word timing with
faster-whisper (MIT). Both run fine on a normal CPU, no GPU needed."""
from __future__ import annotations

import logging
import re
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from ..config import get_settings

log = logging.getLogger(__name__)
SAMPLE_RATE = 24000

# Kokoro English voices. a = American, b = British; f = female, m = male.
KOKORO_VOICES = [
    "af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky", "af_nova", "af_river", "af_jessica",
    "af_kore", "af_aoede", "af_alloy",
    "am_michael", "am_adam", "am_echo", "am_eric", "am_fenrir", "am_liam", "am_onyx", "am_puck",
    "bf_emma", "bf_isabella", "bf_alice", "bf_lily",
    "bm_george", "bm_fable", "bm_lewis", "bm_daniel",
]

DEFAULT_VOICES = {"Yuto": "am_michael", "Ayane": "af_bella", "Mio": "af_heart", "Shun": "am_echo", "Boss": "bm_george"}

_lock = threading.Lock()
_pipelines: dict[str, object] = {}
_whisper = None


def _kokoro(lang: str):
    with _lock:
        if lang not in _pipelines:
            from kokoro import KPipeline  # heavy import, load on first use

            _pipelines[lang] = KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M")
        return _pipelines[lang]


def _speakable(text: str) -> str:
    text = text.replace("...", "…")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def synthesize(text: str, voice: str, speed: float, out: Path) -> float:
    """Write a 24 kHz mono WAV and return its length in seconds."""
    backend = get_settings().tts_backend
    if backend == "silent":
        # Test backend: silence roughly as long as speech would be.
        secs = max(0.8, len(text.split()) / 2.6 / max(speed, 0.5))
        audio = np.zeros(int(secs * SAMPLE_RATE), dtype=np.float32)
    else:
        pipe = _kokoro(voice[0] if voice[:1] in ("a", "b") else "a")
        chunks = [np.asarray(r.audio, dtype=np.float32) for r in pipe(_speakable(text), voice=voice, speed=speed)
                  if r.audio is not None]
        if not chunks:
            raise RuntimeError(f"TTS produced no audio for: {text[:60]}")
        audio = np.concatenate(chunks)
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(out, audio, SAMPLE_RATE)
    return len(audio) / SAMPLE_RATE


def word_timings(audio: Path) -> list[dict]:
    """Word start/end times from Whisper. Returns [] if Whisper is off or fails."""
    global _whisper
    s = get_settings()
    if not s.use_whisper or s.tts_backend == "silent":
        return []
    try:
        with _lock:
            if _whisper is None:
                from faster_whisper import WhisperModel

                _whisper = WhisperModel(s.whisper_model, device="cpu", compute_type="int8")
        segments, _ = _whisper.transcribe(str(audio), language="en", word_timestamps=True, beam_size=1)
        return [{"w": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
                for seg in segments for w in (seg.words or [])]
    except Exception as e:  # subtitles fall back to even timing
        log.warning("Whisper failed: %s", e)
        return []

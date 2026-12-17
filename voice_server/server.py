"""Anime Studio voice server: emotional voices and translation on a GPU (RunPod or your own).

Runs next to ComfyUI on the same pod. Models (all allow monetized use):
  - Qwen3-TTS 1.7B CustomVoice (Apache 2.0): English, Mandarin and 8 more languages, with an
    emotion instruction per line ("tired and quiet", "shouting, angry").
  - Indic Parler-TTS (Apache 2.0): Hindi, Tamil, Telugu, Bengali, Marathi and more, with named
    speakers and an emotion description. Runs in its own process (indic_worker.py) because it
    needs an older transformers version.
  - Qwen3 8B (Apache 2.0): translates the script for dubbing and writes a short emotion note per line.

Endpoints (send "Authorization: Bearer <password>"; the password is VOICE_PASSWORD, or the pod's
COMFYUI_PASSWORD when that is not set):
  GET  /health                -> {"ok": true, "gpu": "...", "engines": [...]}
  POST /tts                   -> audio/wav  {engine, text, language, speaker, instruct, gender, seed}
  POST /translate             -> {"lines": [{"id", "text", "emotion"}]}
  POST /free                  -> unloads all models from the GPU
"""
from __future__ import annotations

import gc
import hmac
import io
import json
import os
import re
import threading

import numpy as np
import requests
import soundfile as sf
import torch
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

PASSWORD = os.environ.get("VOICE_PASSWORD") or os.environ.get("COMFYUI_PASSWORD") or ""
INDIC_URL = os.environ.get("INDIC_WORKER_URL", "http://127.0.0.1:8011")
TTS_MODEL = os.environ.get("QWEN_TTS_MODEL", "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice")
LLM_MODEL = os.environ.get("TRANSLATE_MODEL", "Qwen/Qwen3-8B")
DEVICE = "cuda:0" if torch.cuda.is_available() else "cpu"

app = FastAPI(title="Anime Studio voice server")
_lock = threading.Lock()
_tts = None
_llm = None

QWEN_LANGS = {"en": "English", "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "de": "German",
              "fr": "French", "ru": "Russian", "pt": "Portuguese", "es": "Spanish", "it": "Italian"}
INDIC_LANGS = {"hi", "ta", "te", "bn", "mr", "gu", "kn", "ml", "pa", "or", "as", "ur", "ne", "sa"}
LANG_NAMES = {"en": "English", "zh": "Simplified Chinese (Mandarin)", "hi": "Hindi", "ta": "Tamil", "te": "Telugu",
              "bn": "Bengali", "mr": "Marathi", "gu": "Gujarati", "kn": "Kannada", "ml": "Malayalam",
              "pa": "Punjabi", "ja": "Japanese", "ko": "Korean", "es": "Spanish", "fr": "French",
              "de": "German", "pt": "Portuguese", "ru": "Russian", "it": "Italian"}


def auth(authorization: str = Header(default="")) -> None:
    if not PASSWORD:
        return
    token = authorization.split(" ", 1)[1] if authorization.lower().startswith("bearer ") else ""
    if not hmac.compare_digest(token.encode(), PASSWORD.encode()):
        raise HTTPException(401, "Wrong or missing password")


def _free_llm() -> None:
    global _llm
    if _llm is not None:
        _llm = None
        gc.collect()
        torch.cuda.empty_cache()


def _free_tts() -> None:
    global _tts
    if _tts is not None:
        _tts = None
        gc.collect()
        torch.cuda.empty_cache()


def tts_model():
    global _tts
    if _tts is None:
        _free_llm()  # keep GPU memory for one model at a time
        from qwen_tts import Qwen3TTSModel

        _tts = Qwen3TTSModel.from_pretrained(TTS_MODEL, device_map=DEVICE, dtype=torch.bfloat16,
                                             attn_implementation="sdpa")
    return _tts


def llm():
    global _llm
    if _llm is None:
        _free_tts()
        from transformers import AutoModelForCausalLM, AutoTokenizer

        tok = AutoTokenizer.from_pretrained(LLM_MODEL)
        model = AutoModelForCausalLM.from_pretrained(LLM_MODEL, torch_dtype=torch.bfloat16, device_map=DEVICE)
        _llm = (tok, model)
    return _llm


@app.get("/health")
def health(_: None = Depends(auth)):
    indic = False
    try:
        indic = requests.get(f"{INDIC_URL}/health", timeout=3).ok
    except requests.RequestException:
        pass
    return {"ok": True, "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
            "engines": ["qwen"] + (["indic"] if indic else []), "translate_model": LLM_MODEL,
            "languages": sorted(set(QWEN_LANGS) | (INDIC_LANGS if indic else set())),
            "disk_free_gb": _disk_free()}


def _disk_free():
    try:
        from trainer import disk_free_gb

        return disk_free_gb()
    except Exception:  # noqa: BLE001
        return None


class TTSIn(BaseModel):
    engine: str = "qwen"  # qwen | indic
    text: str
    language: str = "en"
    speaker: str = ""
    instruct: str = ""  # emotion / delivery, in English
    gender: str = ""  # male | female (helps Indic voices without a named speaker)
    seed: int = 1234


def _wav_bytes(audio: np.ndarray, sr: int) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, np.asarray(audio, dtype=np.float32).squeeze(), sr, format="WAV")
    return buf.getvalue()


@app.post("/tts")
def tts(body: TTSIn, _: None = Depends(auth)):
    if not body.text.strip():
        raise HTTPException(400, "Empty text")
    if body.engine == "indic" or body.language in INDIC_LANGS:
        with _lock:
            _free_tts()
            _free_llm()
        r = requests.post(f"{INDIC_URL}/tts", json=body.model_dump(), timeout=600)
        if not r.ok:
            raise HTTPException(r.status_code, r.text[:500])
        return Response(r.content, media_type="audio/wav")
    lang = QWEN_LANGS.get(body.language, "Auto")
    with _lock:
        try:
            requests.post(f"{INDIC_URL}/free", timeout=5)
        except requests.RequestException:
            pass
        torch.manual_seed(body.seed)
        model = tts_model()
        wavs, sr = model.generate_custom_voice(text=body.text, language=lang, speaker=body.speaker or "Ryan",
                                               instruct=body.instruct or "")
    return Response(_wav_bytes(wavs[0], sr), media_type="audio/wav")


class TLine(BaseModel):
    id: int
    speaker: str = ""
    text: str


class TranslateIn(BaseModel):
    lines: list[TLine]
    target: str  # language code; "en" = only write emotion notes
    source: str = "en"
    context: str = ""  # series name, characters, scene notes


SYSTEM = (
    "You are a professional anime dubbing writer. You adapt scripts for voice actors. "
    "Keep each character's personality, keep names as they are, and write natural spoken {lang} that a "
    "native viewer would hear in a good dub (not word-for-word, not formal written style). Keep each line "
    "about as long to say as the original, so it fits the same scene. For every line also write a short "
    "English acting note for the voice actor (at most 8 words, e.g. 'tired, quiet, a little bitter'). "
    "Answer with JSON only: a list of objects with keys id, text, emotion."
)
SYSTEM_EN = (
    "You are an anime voice director. For every line write a short English acting note for the voice actor "
    "(at most 8 words, e.g. 'tired, quiet, a little bitter'). Answer with JSON only: a list of objects with "
    "keys id, text (the line unchanged) and emotion."
)


def _chat(messages: list[dict], max_new_tokens: int = 4096) -> str:
    tok, model = llm()
    prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    ids = tok(prompt, return_tensors="pt").to(model.device)
    out = model.generate(**ids, max_new_tokens=max_new_tokens, do_sample=False)
    return tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)


def _parse(text: str) -> list[dict]:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    m = re.search(r"\[.*\]", text, flags=re.S)
    return json.loads(m.group(0) if m else text)


@app.post("/translate")
def translate(body: TranslateIn, _: None = Depends(auth)):
    lang = LANG_NAMES.get(body.target, body.target)
    system = SYSTEM_EN if body.target == body.source else SYSTEM.format(lang=lang)
    result: list[dict] = []
    batch = 20
    with _lock:
        for i in range(0, len(body.lines), batch):
            part = body.lines[i:i + batch]
            payload = [{"id": ln.id, "speaker": ln.speaker, "text": ln.text} for ln in part]
            user = (f"Context: {body.context}\n\n" if body.context else "") + \
                f"Lines ({LANG_NAMES.get(body.source, body.source)} -> {lang}):\n" + \
                json.dumps(payload, ensure_ascii=False)
            for attempt in range(2):
                try:
                    got = _parse(_chat([{"role": "system", "content": system}, {"role": "user", "content": user}]))
                    by_id = {int(g["id"]): g for g in got if isinstance(g, dict) and "id" in g}
                    for ln in part:
                        g = by_id.get(ln.id) or {}
                        text = ln.text if body.target == body.source else str(g.get("text") or "").strip()
                        result.append({"id": ln.id, "text": text, "emotion": str(g.get("emotion") or "").strip()})
                    break
                except (ValueError, KeyError, TypeError):
                    if attempt == 1:
                        raise HTTPException(502, "The translation model did not return valid JSON. Try again.")
    return {"lines": result}


def _before_training() -> None:
    """Training needs the whole GPU: drop the voice/translation models and ask ComfyUI to unload."""
    with _lock:
        _free_tts()
        _free_llm()
    for url in (INDIC_URL + "/free", os.environ.get("COMFY_LOCAL_URL", "http://127.0.0.1:8188") + "/free"):
        try:
            requests.post(url, json={"unload_models": True, "free_memory": True}, timeout=10)
        except requests.RequestException:
            pass


try:  # face training (ai-toolkit); the voice server still works if it is missing
    from trainer import make_router

    app.include_router(make_router(auth, _before_training))
except ImportError:
    pass


@app.post("/free")
def free(_: None = Depends(auth)):
    with _lock:
        _free_tts()
        _free_llm()
    try:
        requests.post(f"{INDIC_URL}/free", timeout=5)
    except requests.RequestException:
        pass
    return {"ok": True}

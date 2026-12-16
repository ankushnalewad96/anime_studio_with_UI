"""Indic Parler-TTS (Apache 2.0) worker: Hindi, Tamil, Telugu, Bengali, Marathi and more.

Runs in its own Python environment (it needs transformers 4.46.1) and only listens on 127.0.0.1.
server.py forwards Indian-language requests here.
"""
from __future__ import annotations

import gc
import io
import threading

import numpy as np
import soundfile as sf
import torch
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

MODEL = "ai4bharat/indic-parler-tts"
DEVICE = "cuda:0" if torch.cuda.is_available() else "cpu"
app = FastAPI()
_lock = threading.Lock()
_m = None


def model():
    global _m
    if _m is None:
        from parler_tts import ParlerTTSForConditionalGeneration
        from transformers import AutoTokenizer

        m = ParlerTTSForConditionalGeneration.from_pretrained(MODEL).to(DEVICE)
        tok = AutoTokenizer.from_pretrained(MODEL)
        desc_tok = AutoTokenizer.from_pretrained(m.config.text_encoder._name_or_path)
        _m = (m, tok, desc_tok)
    return _m


class TTSIn(BaseModel):
    text: str
    language: str = "hi"
    speaker: str = ""
    instruct: str = ""
    gender: str = ""
    seed: int = 1234
    engine: str = "indic"


def describe(b: TTSIn) -> str:
    who = f"{b.speaker}'s voice" if b.speaker else (f"A {b.gender} speaker's voice" if b.gender else "The voice")
    mood = f" with a {b.instruct.strip().rstrip('.')} delivery" if b.instruct.strip() else ""
    return (f"{who} is expressive{mood}, at a natural pace, very close to the microphone. "
            "The recording is of very high quality with no background noise.")


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/tts")
def tts(b: TTSIn):
    if not b.text.strip():
        raise HTTPException(400, "Empty text")
    with _lock:
        m, tok, desc_tok = model()
        torch.manual_seed(b.seed)
        d = desc_tok(describe(b), return_tensors="pt").to(DEVICE)
        p = tok(b.text, return_tensors="pt").to(DEVICE)
        gen = m.generate(input_ids=d.input_ids, attention_mask=d.attention_mask,
                         prompt_input_ids=p.input_ids, prompt_attention_mask=p.attention_mask)
        audio = gen.cpu().numpy().squeeze().astype(np.float32)
        sr = m.config.sampling_rate
    buf = io.BytesIO()
    sf.write(buf, audio, sr, format="WAV")
    return Response(buf.getvalue(), media_type="audio/wav")


@app.post("/free")
def free():
    global _m
    with _lock:
        _m = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    return {"ok": True}

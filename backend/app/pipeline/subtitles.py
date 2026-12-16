"""Big burned-in subtitles (ASS, rendered by FFmpeg/libass) plus an .srt file
you can upload to YouTube as closed captions."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Cue:
    start: float
    end: float
    text: str
    style: str = "Sub"


_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")


def _chunk_cjk(text: str, max_chars: int = 14) -> list[list[str]]:
    """Chinese/Japanese have no spaces: break after punctuation, else every ~14 characters."""
    chunks, cur = [], ""
    for ch in text.strip():
        cur += ch
        if (ch in "。！？!?…，,、；;" and len(cur) >= 4) or len(cur) >= max_chars:
            chunks.append([cur.strip()])
            cur = ""
    if cur.strip():
        if chunks and len(cur.strip()) <= 3:
            chunks[-1][0] += cur.strip()
        else:
            chunks.append([cur.strip()])
    return chunks


def chunk_words(text: str, max_words: int = 6, max_chars: int = 32) -> list[list[str]]:
    """Split a line into short caption chunks, preferring to break after punctuation."""
    if len(_CJK.findall(text)) > len(text) / 3:
        return _chunk_cjk(text)
    words = text.split()
    chunks: list[list[str]] = []
    cur: list[str] = []
    for w in words:
        if cur and (len(cur) >= max_words or len(" ".join(cur + [w])) > max_chars):
            chunks.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?…।]$|[.]{3}$", w) and len(cur) >= 2:
            chunks.append(cur)
            cur = []
    if cur:
        if chunks and len(cur) == 1 and len(" ".join(chunks[-1] + cur)) <= max_chars + 8:
            chunks[-1].extend(cur)
        else:
            chunks.append(cur)
    return chunks


def line_cues(text: str, start: float, duration: float, words: list[dict] | None = None) -> list[Cue]:
    chunks = chunk_words(text)
    n_words = sum(len(c) for c in chunks)
    cues: list[Cue] = []
    if words and abs(len(words) - n_words) <= max(2, n_words // 4):
        # Map our word index to Whisper's word index and use its times.
        def t_at(i: int, end: bool) -> float:
            j = min(len(words) - 1, round(i * (len(words) - 1) / max(1, n_words - 1)))
            return words[j]["end" if end else "start"]

        i = 0
        for c in chunks:
            s, e = t_at(i, False), t_at(i + len(c) - 1, True)
            cues.append(Cue(start + s, start + max(e, s + 0.4), " ".join(c)))
            i += len(c)
    else:
        total = sum(len(" ".join(c)) for c in chunks) or 1
        t = start
        for c in chunks:
            d = duration * len(" ".join(c)) / total
            cues.append(Cue(t, t + d, " ".join(c)))
            t += d
    # close small gaps so captions do not flicker
    for a, b in zip(cues, cues[1:]):
        if 0 < b.start - a.end < 0.35:
            a.end = b.start
    if cues:
        cues[-1].end = min(start + duration + 0.15, max(cues[-1].end, start + duration))
    return cues


def _ts_ass(t: float) -> str:
    t = max(0.0, t)
    h, m = int(t // 3600), int(t % 3600 // 60)
    return f"{h}:{m:02d}:{t % 60:05.2f}"


def _ts_srt(t: float) -> str:
    t = max(0.0, t)
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def write_ass(cues: list[Cue], path, width: int, height: int, font: str = "Poppins ExtraBold") -> None:
    portrait = height > width
    sub_size = int(height * (0.040 if portrait else 0.068))
    sub_margin = int(height * (0.33 if portrait else 0.12))  # Shorts: middle of screen; episode: lower third
    title_size = int(height * (0.05 if portrait else 0.085))
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{font},{sub_size},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,1,0,1,{max(3, sub_size // 14)},2,2,60,60,{sub_margin},1
Style: Title,{font},{title_size},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,2,0,1,{max(4, title_size // 12)},3,5,80,80,0,1
Style: Top,{font},{int(title_size * 0.7)},&H0000E5FF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,2,0,1,{max(3, title_size // 14)},2,8,80,80,{int(height * 0.08)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(header)
        for c in cues:
            fade = "{\\fad(120,120)}" if c.style != "Sub" else ""
            f.write(f"Dialogue: 0,{_ts_ass(c.start)},{_ts_ass(c.end)},{c.style},,0,0,0,,{fade}{_esc(c.text)}\n")


def write_srt(cues: list[Cue], path) -> None:
    subs = [c for c in cues if c.style == "Sub"]
    with open(path, "w", encoding="utf-8") as f:
        for i, c in enumerate(subs, 1):
            f.write(f"{i}\n{_ts_srt(c.start)} --> {_ts_srt(c.end)}\n{c.text}\n\n")

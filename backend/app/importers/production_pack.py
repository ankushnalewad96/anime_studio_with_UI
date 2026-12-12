"""Read a production pack (the Episode 1 doc exported as Markdown or plain text)
into characters, shots, lines and shorts.

The format it understands is the one used by "My Second First Year: Episode 1
production pack":

  Script lines:   Yuto (VO): [1] At thirty years old... [2] And then...
  Character block: Y18: Yuto at 18. ... Upload Y18_master.png.   followed by a ``` block
  Style block:    3D look (ends every prompt):                    followed by a ``` block
  Shots:          Shot 1 · "line" · Upload: Y30                    followed by a ``` block
                  Motion: ... | Still: ...
                  End pose: ...      (optional, fights: how the move ends; the clip goes start -> end)
                  Action: yes / no   (optional, fights; otherwise found from words like punch, kick, sword)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

FENCE = "```"


@dataclass
class PackCharacter:
    key: str
    name: str
    description: str
    aliases: list[str] = field(default_factory=list)


@dataclass
class PackLine:
    shot_number: int
    order: int
    speaker: str
    kind: str  # voice | title | sfx
    text: str


@dataclass
class PackShot:
    number: int
    scene_number: int
    scene_title: str
    quote: str
    prompt: str = ""
    refs: list[str] = field(default_factory=list)
    animate: bool = False
    motion_prompt: str = ""
    memory: bool = False
    overlay_text: str = ""
    reuse_of: int | None = None
    min_duration: float = 0.0
    notes: str = ""
    action: bool | None = None
    end_prompt: str = ""


@dataclass
class PackShort:
    title: str
    shot_numbers: list[int]
    end_text: str = ""


@dataclass
class Pack:
    title: str = ""
    episode_title: str = ""
    style_suffix: str = ""
    characters: list[PackCharacter] = field(default_factory=list)
    shots: list[PackShot] = field(default_factory=list)
    lines: list[PackLine] = field(default_factory=list)
    shorts: list[PackShort] = field(default_factory=list)


def _clean(line: str) -> str:
    """Remove Markdown decoration (bold, headings, list bullets, backslash escapes)."""
    line = line.replace("\\", "")
    line = re.sub(r"^\s*#+\s*", "", line)
    line = re.sub(r"^\s*[-*]\s+(?=\S)", "", line)
    return line.replace("**", "").replace("__", "").strip()


def _blocks(text: str) -> list[tuple[str, str | None]]:
    """Split into (kind, content): ('line', text) or ('code', text)."""
    out: list[tuple[str, str | None]] = []
    in_code = False
    buf: list[str] = []
    for raw in text.splitlines():
        if raw.strip().startswith(FENCE):
            if in_code:
                out.append(("code", "\n".join(buf).strip()))
                buf = []
            in_code = not in_code
            continue
        if in_code:
            buf.append(raw)
        elif raw.strip():
            out.append(("line", _clean(raw)))
    return out


_SPEAKER_RE = re.compile(r"^([A-Z][A-Za-z]+)(?:\s*\(([^)]*)\))?:\s*(\[\d+\].*)$")
_SEG_RE = re.compile(r"\[(\d+)\]")
_SHOT_RE = re.compile(r"^Shot\s+(\d+)\s*·\s*(.*)$")
_SCENE_SHOTS_RE = re.compile(r"^Scene\s+(\d+)\s+shots:\s*(.*)$")
_CHAR_RE = re.compile(r"^([A-Z][A-Z0-9]{1,3}):\s+(.+)$")


def _speaker_name(label: str) -> str:
    return label.strip().split()[0]


def parse_production_pack(text: str) -> Pack:
    pack = Pack()
    items = _blocks(text)
    lines_text = [c for k, c in items if k == "line"]
    if lines_text:
        pack.title = lines_text[0]
        m = re.search(r"Episode\s+\d+,?\s*\"([^\"]+)\"", " ".join(lines_text[:6]))
        if m:
            pack.episode_title = m.group(1)

    # ---- Script lines -------------------------------------------------
    order_in_shot: dict[int, int] = {}
    for line in lines_text:
        m = _SPEAKER_RE.match(line)
        if m:
            speaker, body = _speaker_name(m.group(1)), m.group(3)
        elif line.startswith("["):
            speaker, body = "", line
        else:
            continue
        parts = _SEG_RE.split(body)
        # parts = ['', '1', ' text ', '2', ' text'...]
        for i in range(1, len(parts) - 1, 2):
            num = int(parts[i])
            seg = parts[i + 1].strip()
            if not seg:
                continue
            kind = "voice"
            if seg.lower().startswith("title:"):
                kind, seg = "title", seg.split(":", 1)[1].strip()
                seg = re.sub(r"\s*\([^)]*\)\s*$", "", seg)
            elif seg.lower().startswith("sound effect:"):
                kind, seg = "sfx", seg.split(":", 1)[1].strip()
            if kind == "voice" and not speaker:
                continue
            o = order_in_shot.get(num, 0)
            order_in_shot[num] = o + 1
            pack.lines.append(PackLine(num, o, speaker if kind == "voice" else "", kind, seg))

    # ---- Style, characters, shots ------------------------------------
    scene_no, scene_title = 0, ""
    current: PackShot | None = None
    pending: str | None = None  # what the next code block belongs to
    pending_char: PackCharacter | None = None
    for kind, content in items:
        if kind == "code":
            if pending == "style":
                pack.style_suffix = content
            elif pending == "char" and pending_char:
                pending_char.description = content
                pack.characters.append(pending_char)
                pending_char = None
            elif pending == "shot" and current:
                current.prompt = content
            pending = None
            continue
        line = content or ""
        if line.lower().startswith("3d look"):
            pending = "style"
            continue
        m = _SCENE_SHOTS_RE.match(line)
        if m:
            scene_no, scene_title = int(m.group(1)), m.group(2).strip()
            continue
        m = _SHOT_RE.match(line)
        if m:
            current = _parse_shot_header(int(m.group(1)), m.group(2), scene_no, scene_title)
            pack.shots.append(current)
            pending = "shot"
            continue
        if current and re.match(r"(?i)^end pose:", line):
            current.end_prompt = line.split(":", 1)[1].strip()
            continue
        if current and re.match(r"(?i)^action:", line):
            current.action = line.split(":", 1)[1].strip().lower() in ("yes", "y", "true", "1", "fight")
            continue
        if current and (line.startswith("Motion:") or line.startswith("Still:")):
            body = line.split(":", 1)[1].strip()
            if line.startswith("Motion:"):
                current.animate = True
                current.motion_prompt = re.split(r"(?<=\.)\s+(?=Put |Add )", body)[0].strip()
            else:
                current.notes = body
            t = re.search(r"Add the text \"([^\"]+)\"", body)
            if t:
                current.overlay_text = t.group(1)
            d = re.search(r"\((\d+)\s+seconds\)", body)
            if d:
                current.min_duration = float(d.group(1))
            continue
        if not pack.shots:  # character blocks come before the shot list
            m = _CHAR_RE.match(line)
            if m:
                code, rest = m.group(1), m.group(2)
                up = re.search(r"Upload\s+([A-Za-z0-9]+)_master", rest)
                alias = up.group(1) if up else ""
                name = rest.split(".")[0].strip()
                if name.lower().startswith("the "):
                    name = name[4:]
                key = (alias or name.split()[0]).upper()
                aliases = sorted({a for a in (alias, code, name.split()[0]) if a})
                pending_char = PackCharacter(key=key, name=name, description="", aliases=aliases)
                pending = "char"
                continue

    _apply_post_production_notes(pack, lines_text)
    pack.shorts = _parse_shorts(text)
    return pack


def _parse_shot_header(num: int, rest: str, scene_no: int, scene_title: str) -> PackShot:
    parts = [p.strip() for p in rest.split("·")]
    quote = parts[0].strip().strip('"') if parts else ""
    shot = PackShot(number=num, scene_number=scene_no, scene_title=scene_title, quote=quote)
    tail = " · ".join(parts[1:])
    m = re.search(r"Upload:\s*(.+)$", tail)
    if m:
        shot.refs = [] if m.group(1).strip().lower() == "none" else [
            r.strip() for r in re.split(r"\+|,| and ", m.group(1)) if r.strip()
        ]
    m = re.search(r"Reuse your shot (\d+)", rest)
    if m:
        shot.reuse_of = int(m.group(1))
        shot.notes = rest
        if "flashback" in rest.lower():
            shot.memory = True
    return shot


def _numbers(s: str) -> list[int]:
    out: list[int] = []
    for a, b in re.findall(r"(\d+)(?:\s*to\s*(\d+))?", s):
        out.extend(range(int(a), int(b) + 1) if b else [int(a)])
    return out


def _apply_post_production_notes(pack: Pack, lines_text: list[str]) -> None:
    by_num = {s.number: s for s in pack.shots}
    title_lines = {l.shot_number: l.text for l in pack.lines if l.kind == "title"}
    for n, t in title_lines.items():
        if n in by_num and not by_num[n].overlay_text:
            by_num[n].overlay_text = t
            by_num[n].min_duration = by_num[n].min_duration or 3.0
    for line in lines_text:
        low = line.lower()
        if low.startswith("flashback look"):
            m = re.search(r"over shots? (.+?)\.", line)
            if m:
                for n in _numbers(m.group(1)):
                    if n in by_num:
                        by_num[n].memory = True
        if low.startswith("on-screen text"):
            for txt, n in re.findall(r"\"([^\"]+)\" on shot (\d+)", line):
                if int(n) in by_num:
                    by_num[int(n)].overlay_text = txt


def _parse_shorts(text: str) -> list[PackShort]:
    flat = re.sub(r"\n\s*\|", " |", text)
    shorts: list[PackShort] = []
    for m in re.finditer(r"^\|?\s*(\d)\.\s*([^|\n]+?)\s*\|[^|\n]*\|[^|\n]*\|\s*([\d,\s]+?)\s*\|", flat, re.M):
        nums = [int(x) for x in re.findall(r"\d+", m.group(3))]
        title = _clean(m.group(2))
        end = ""
        e = re.search(
            rf"Short {m.group(1)}:.*?End (?:card|text)[^\"]*\"([^\"]+)\"", text, re.S
        )
        if e:
            end = e.group(1)
        shorts.append(PackShort(title=title, shot_numbers=nums, end_text=end))
    return shorts

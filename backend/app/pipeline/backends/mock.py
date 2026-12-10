"""Mock generator: makes placeholder pictures and clips without any GPU.

Use it to test the whole pipeline (voice, subtitles, editing, Shorts) before
you have a GPU. Set GEN_BACKEND=mock or switch it on the Settings page.
"""
from __future__ import annotations

import hashlib
import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def _font(size: int):
    for name in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def mock_image(prompt: str, refs: list[Path], width: int, height: int, out: Path, label: str = "", seed: int = 0) -> None:
    h = hashlib.md5(f"{prompt}{seed}".encode()).digest()
    c1, c2 = (h[0] // 2, h[1] // 2, 60 + h[2] // 3), (40 + h[3] // 2, h[4] // 3, h[5] // 2)
    img = Image.new("RGB", (width, height), c1)
    d = ImageDraw.Draw(img)
    for y in range(height):  # vertical gradient
        t = y / height
        d.line([(0, y), (width, y)], fill=tuple(int(a * (1 - t) + b * t) for a, b in zip(c1, c2)))
    x = 40
    for r in refs[:3]:  # show which master pictures were used
        try:
            th = ImageOps.contain(Image.open(r).convert("RGB"), (height // 3, height // 3))
            img.paste(th, (x, 40))
            x += th.width + 20
        except Exception:
            pass
    d.text((40, height // 2 - 40), label or "MOCK", font=_font(64), fill="white")
    wrapped = "\n".join(textwrap.wrap(prompt, 90)[:6])
    d.multiline_text((40, height // 2 + 50), wrapped, font=_font(24), fill=(230, 230, 230))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)


def mock_clip(image: Path, out: Path, seconds: float, fps: int, width: int, height: int) -> None:
    """Slow zoom over the still, as a stand-in for an animated clip."""
    frames = int(seconds * fps)
    vf = (
        f"scale={width * 2}:{height * 2},zoompan=z='min(zoom+0.0015,1.25)':d={frames}"
        f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", str(image), "-vf", vf,
         "-frames:v", str(frames), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)],
        check=True,
    )

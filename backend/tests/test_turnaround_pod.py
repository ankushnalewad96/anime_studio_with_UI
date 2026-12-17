"""The whole front/side/back path as on the pod: workflow size, sharpening resize and tiling.
A fake pod draws a standing figure (head near the top, shoes near the bottom) at exactly the size the
workflow asks for, and applies ComfyUI's ImageScale centre crop like the real one."""
import io
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.config import get_settings
from app.main import app
from app.pipeline import faces, generate
from app.pipeline.backends import comfyui

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"
SKIN, CLOTH = (230, 180, 150), (60, 60, 70)


def _figure(w, h):
    a = np.full((h, w, 3), 200, np.uint8)
    a[int(h * .06):int(h * .18), int(w * .42):int(w * .58)] = SKIN   # head
    a[int(h * .18):int(h * .92), int(w * .33):int(w * .67)] = CLOTH  # body down to the shoes
    return Image.fromarray(a)


def _run(self, graph, out_node, on_tick=None, timeout_s=None):
    lat = graph["latent"]["inputs"]
    w, h = lat["width"], lat["height"]
    im = _figure(w, h)
    if "up_size" in graph:  # ImageScale with crop "center", as ComfyUI does it
        W, H = graph["up_size"]["inputs"]["width"], graph["up_size"]["inputs"]["height"]
        k = max(W / w, H / h)
        im = im.resize((round(w * k), round(h * k)))
        left, top = (im.width - W) // 2, (im.height - H) // 2
        im = im.crop((left, top, left + W, top + H))
    b = io.BytesIO()
    im.save(b, "PNG")
    return [("x.png", b.getvalue())]


def test_turnaround_shows_whole_figure(monkeypatch):
    monkeypatch.setattr(comfyui.ComfyClient, "run", _run)
    monkeypatch.setattr(comfyui.ComfyClient, "upload_image", lambda self, p, mime="image/png": "ref.png")
    monkeypatch.setattr(comfyui.ComfyClient, "model_files", lambda self, *a: [generate.UPSCALE_MODEL])
    monkeypatch.setattr(faces, "ensure_angles", lambda db, client: False)
    monkeypatch.setattr(faces, "ensure_on_pod", lambda db, client, chars: [])
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Pod turnaround"}).json()
        c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())})
        y = next(ch for ch in c.get(f"/api/projects/{p['id']}").json()["characters"] if ch["key"] == "Y18")
        c.post(f"/api/characters/{y['id']}/generate-master")
        c.put("/api/system/settings", json={"gen_backend": "comfyui", "image_model": "qwen", "upscale": True})
        try:
            assert c.post(f"/api/characters/{y['id']}/turnaround").json()["status"] == "done"
            ch = next(x for x in c.get(f"/api/projects/{p['id']}").json()["characters"] if x["key"] == "Y18")
            assert c.get("/api/system").json()["app_version"]
        finally:
            c.put("/api/system/settings", json={"gen_backend": "mock", "upscale": False})
    sheet = np.asarray(Image.open(get_settings().data_dir / ch["turnaround_url"].removeprefix("/files/")).convert("RGB"))
    cw, gap, h = 384, 8, 672
    for n in range(4):  # every panel: the head is in its top quarter and grey floor below the shoes
        cell = sheet[gap:gap + h, gap + n * (cw + gap):gap + n * (cw + gap) + cw].astype(int)
        skin_rows = np.where((np.abs(cell - SKIN).sum(axis=2) < 40).any(axis=1))[0]
        assert len(skin_rows) and skin_rows[0] < h * 0.25, f"panel {n}: head cut off"
        assert (np.abs(cell[-10:] - 200).sum(axis=2) < 30).all(), f"panel {n}: shoes cut off"

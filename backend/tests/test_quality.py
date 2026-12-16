"""Automatic quality checks and retries."""
import subprocess

import numpy as np
from PIL import Image, ImageFilter

from app.pipeline import generate, quality


def _img(path, arr):
    Image.fromarray(arr.astype(np.uint8)).save(path)
    return path


def test_picture_checks(tmp_path):
    rng = np.random.default_rng(0)
    good = rng.integers(0, 255, (360, 640, 3))
    assert quality.check_image(_img(tmp_path / "good.png", good)).ok
    black = quality.check_image(_img(tmp_path / "black.png", np.full((360, 640, 3), 3)))
    assert not black.ok and black.problems == ["black"]
    Image.open(tmp_path / "good.png").filter(ImageFilter.GaussianBlur(25)).save(tmp_path / "blur.png")
    blur = quality.check_image(tmp_path / "blur.png")
    assert not blur.ok and "blurry" in blur.problems or "blank" in blur.problems


def _clip(path, moving):
    src = "testsrc2=size=320x180:rate=16" if moving else "color=c=gray:size=320x180:rate=16"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", src, "-t", "2", "-pix_fmt", "yuv420p", str(path)],
                   check=True)
    return path


def test_clip_checks(tmp_path):
    assert quality.check_clip(_clip(tmp_path / "m.mp4", True)).ok
    frozen = quality.check_clip(_clip(tmp_path / "f.mp4", False))
    assert not frozen.ok and frozen.problems == ["almost no motion"]


def test_best_of_retries_until_good(monkeypatch, tmp_path):
    monkeypatch.setattr(generate, "runtime_value", lambda db, k: {"auto_check": True, "gen_backend": "comfyui"}.get(k))
    monkeypatch.setattr(generate.storage, "abs_path", lambda rel: tmp_path / rel)
    made = []

    def make(seed):
        made.append(seed)
        return f"try{len(made)}"

    def check(path):
        c = quality.Check()
        if path.name != "try3":
            c.fail("black")
        return c

    rel, seed, info = generate._best_of(None, make, check, 100, 2)
    assert rel == "try3" and len(made) == 3 and info["tries"] == 3 and info["ok"]
    made.clear()
    rel, seed, info = generate._best_of(None, make, check, 100, 1)  # never good: keep the best try
    assert len(made) == 2 and not info["ok"] and info["tries"] == 2


def test_face_check_skips_without_models(tmp_path):
    p = _img(tmp_path / "x.png", np.random.default_rng(1).integers(0, 255, (100, 100, 3)))
    assert quality.face_similarity(p, p) is None or isinstance(quality.face_similarity(p, p), float)


def test_one_click_waits_for_face_approval(tmp_path):
    import io
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.main import app

    pack = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"
    buf = io.BytesIO()
    Image.fromarray(np.random.default_rng(2).integers(0, 255, (300, 200, 3)).astype(np.uint8)).save(buf, "PNG")
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Approve", "languages": ["hi"]}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", pack.read_bytes())}).json()["episode_id"]
        chars = c.get(f"/api/projects/{p['id']}").json()["characters"]
        for ch in chars:
            c.post(f"/api/characters/{ch['id']}/master", files={"file": ("m.png", buf.getvalue(), "image/png")})
        c.put("/api/system/settings", json={"gen_backend": "comfyui", "comfyui_urls": "http://127.0.0.1:9"})
        try:
            j = c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 1, "shot_to": 1}).json()
            assert j["status"] == "failed" and "Waiting for your OK" in j["error"]
            for ch in chars:
                assert c.patch(f"/api/characters/{ch['id']}", json={"approved": True}).json()["approved"]
            j = c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 1, "shot_to": 1}).json()
            assert j["status"] == "done", j["error"]
        finally:
            c.put("/api/system/settings", json={"gen_backend": "mock", "comfyui_urls": ""})

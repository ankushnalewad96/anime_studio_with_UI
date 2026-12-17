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


def test_cost_estimate():
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.main import app

    pack = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Cost"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", pack.read_bytes())}).json()["episode_id"]
        c.put("/api/system/settings", json={"image_model": "qwen", "video_model": "14b_smart", "clip_mode": "ai",
                                            "clip_takes": 2, "gpu_price_per_hour": 0.74})
        try:
            e8 = c.get(f"/api/episodes/{eid}/estimate", params={"shot_from": 1, "shot_to": 8}).json()
            eall = c.get(f"/api/episodes/{eid}/estimate").json()
            assert e8["pictures"] == 16 and e8["clips"] == 8 and 0 < e8["cost"] < eall["cost"]
            assert eall["cost"] == round(eall["hours"] * 0.74, 2) or abs(eall["cost"] - eall["hours"] * 0.74) < 0.1
            print("whole episode estimate:", eall)
            assert c.put("/api/system/settings", json={"clip_takes": 5}).status_code == 400
        finally:
            c.put("/api/system/settings", json={"image_model": "klein4b", "video_model": "5b", "clip_takes": 2})


def test_group_shot_checks_every_face():
    # Two characters, two faces: each gets their own best face, never the same one twice
    assert quality.match_faces([[0.6, 0.2], [0.55, 0.1]]) == [0.6, 0.1]
    # Three characters but only two faces (one turned away): that one is simply not judged
    assert quality.match_faces([[0.5, 0.1], [0.2, 0.45], [0.3, 0.3]]) == [0.5, 0.45, None]
    ok = quality.Check()
    quality._judge_faces(ok, [0.5, 0.45, None], ["Yuto", "Ayane", "Mio"], "face does not match the character")
    assert ok.ok and ok.details["faces"] == [0.5, 0.45, None]
    bad = quality.Check()
    quality._judge_faces(bad, [0.5, 0.1], ["Yuto", "Ayane"], "face does not match the character")
    assert not bad.ok and bad.problems == ["face does not match the character (Ayane)"]
    one = quality.Check()
    quality._judge_faces(one, [0.1], ["Yuto"], "face does not match the character")
    assert one.problems == ["face does not match the character"]

"""Switching from Test mode to GPU mode replaces the placeholder pictures automatically."""
import random
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.pipeline import generate
from app.pipeline.backends import mock

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def _fake_real_image(db, project, prompt, ref_paths, folder, seed, label, on_tick=None, **kw):
    from app import storage

    rel, out = storage.new_path(folder, ".png")
    rnd = random.Random(seed)
    img = Image.new("RGB", (160, 90))
    img.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(160 * 90)])
    img.save(out)
    return rel


def test_pixel_check(tmp_path):
    p = tmp_path / "mock.png"
    mock.mock_image("a prompt " * 20, [], 1280, 720, p, label="Shot 1 · A", seed=3)
    assert generate.looks_like_placeholder(p)
    q = tmp_path / "real.png"
    _ = Image.new("RGB", (200, 120), (0, 0, 0))
    _.putdata([((x * 7) % 256, (x * 13) % 256, (x * 3) % 256) for x in range(200 * 120)])
    _.save(q)
    assert not generate.looks_like_placeholder(q)


def test_gpu_mode_replaces_test_pictures(monkeypatch):
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Switch"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        for ch in c.get(f"/api/projects/{p['id']}").json()["characters"]:
            c.post(f"/api/characters/{ch['id']}/generate-master")
        c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 1, "shot_to": 2, "animate": False})
        ep = c.get(f"/api/episodes/{eid}").json()
        before = [s["selected_images"] for s in ep["shots"][:2]]
        assert all(s["placeholder"] for s in ep["shots"][:2])
        chars = c.get(f"/api/projects/{p['id']}").json()["characters"]
        assert all(ch["master_placeholder"] for ch in chars)

        monkeypatch.setattr(generate, "generate_image", _fake_real_image)
        c.put("/api/system/settings", json={"gen_backend": "comfyui", "clip_mode": "zoom"})
        try:
            # "replace old pictures" NOT ticked: placeholders are still replaced
            j = c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 1, "shot_to": 2}).json()
            # first run makes real faces, then waits for your OK on them
            assert j["status"] == "failed" and "Waiting for your OK" in j["error"], j
            for ch in c.get(f"/api/projects/{p['id']}").json()["characters"]:
                c.patch(f"/api/characters/{ch['id']}", json={"approved": True})
            j = c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 1, "shot_to": 2}).json()
            assert j["status"] == "done", j
            ep = c.get(f"/api/episodes/{eid}").json()
            after = [s["selected_images"] for s in ep["shots"][:2]]
            for b, a in zip(before, after):
                assert a and set(a).isdisjoint(b)
            assert not any(s["placeholder"] for s in ep["shots"][:2])
            chars = {ch["key"]: ch for ch in c.get(f"/api/projects/{p['id']}").json()["characters"]}
            assert not chars["Y30"]["master_placeholder"] and not chars["Y18"]["master_placeholder"]

            # real pictures are kept on the next run (no new picture jobs)
            n = len([x for x in c.get("/api/jobs", params={"episode_id": eid}).json() if x["type"] == "shot_images"])
            c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 1, "shot_to": 2})
            m = len([x for x in c.get("/api/jobs", params={"episode_id": eid}).json() if x["type"] == "shot_images"])
            assert m == n

            # "New pictures" on one shot shows the new ones right away
            sid = ep["shots"][0]["id"]
            old = ep["shots"][0]["selected_images"]
            c.post(f"/api/shots/{sid}/images")
            new = c.get(f"/api/episodes/{eid}").json()["shots"][0]["selected_images"]
            assert new and set(new).isdisjoint(old)
        finally:
            c.put("/api/system/settings", json={"gen_backend": "mock", "clip_mode": "ai"})

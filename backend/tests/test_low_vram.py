"""6 GB GPU preset: low-VRAM pictures and zoom/pan motion instead of AI clips."""
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def test_zoom_clip_mode_episode():
    with TestClient(app) as c:
        r = c.put("/api/system/settings", json={"clip_mode": "zoom", "low_vram": True})
        assert r.status_code == 200, r.text
        cfg = c.get("/api/config").json()
        assert cfg["clip_mode"] == "zoom" and cfg["low_vram"] and cfg["image_size"] == "1280x720"
        try:
            p = c.post("/api/projects", json={"name": "Low VRAM"}).json()
            eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
            for ch in c.get(f"/api/projects/{p['id']}").json()["characters"]:
                c.post(f"/api/characters/{ch['id']}/generate-master")
            j = c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 1, "shot_to": 3}).json()
            assert j["status"] == "done"
            jobs = c.get("/api/jobs", params={"episode_id": eid}).json()
            assert not [x for x in jobs if x["type"] == "shot_clip"], "no AI clip jobs in zoom mode"
            assert not [x for x in jobs if x["status"] == "failed"]
            ep = c.get(f"/api/episodes/{eid}").json()
            assert ep["renders"] and ep["shots"][0]["video_url"] is None
            # asking for an AI clip explains the setting instead of failing silently
            j = c.post(f"/api/shots/{ep['shots'][0]['id']}/clip").json()
            assert j["status"] == "failed" and "zoom/pan" in j["error"]
        finally:
            c.put("/api/system/settings", json={"clip_mode": "ai", "low_vram": False})


def test_replace_old_pictures():
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Redo"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        for ch in c.get(f"/api/projects/{p['id']}").json()["characters"]:
            c.post(f"/api/characters/{ch['id']}/generate-master")
        c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 5, "shot_to": 5, "animate": False})
        before = c.get(f"/api/episodes/{eid}").json()["shots"][4]["selected_images"]
        c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 5, "shot_to": 5, "animate": False, "redo_images": True})
        after = c.get(f"/api/episodes/{eid}").json()["shots"][4]["selected_images"]
        assert before and after and set(before).isdisjoint(after)

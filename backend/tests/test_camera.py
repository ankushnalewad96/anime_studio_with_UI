from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline.generate import auto_camera

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def test_auto_camera():
    assert auto_camera("extreme close-up of his face") == "push_in"
    assert auto_camera("seen from behind walking away alone down a dark street") == "tracking"
    assert auto_camera("anything", action=True) == "handheld"


def test_camera_and_longer_clip():
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Cam"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        proj = c.get(f"/api/projects/{p['id']}").json()
        y30 = next(ch for ch in proj["characters"] if ch["key"] == "Y30")
        c.post(f"/api/characters/{y30['id']}/generate-master")
        s1 = c.get(f"/api/episodes/{eid}").json()["shots"][0]
        assert s1["camera"] == "" and s1["camera_auto"]
        r = c.patch(f"/api/shots/{s1['id']}", json={"camera": "orbit", "min_duration": 12, "animate": True})
        assert r.status_code == 200 and r.json()["camera"] == "orbit"
        assert c.patch(f"/api/shots/{s1['id']}", json={"camera": "fly"}).status_code == 400
        c.post(f"/api/shots/{s1['id']}/images")
        j = c.post(f"/api/shots/{s1['id']}/clip").json()
        assert j["status"] == "done", j
        clip = next(a for a in c.get(f"/api/shots/{s1['id']}/assets").json() if a["kind"] == "video")
        assert "orbits around" in clip["meta"]["prompt"] and clip["meta"]["parts"] == 2
        assert len(c.get("/api/camera-moves").json()) >= 8

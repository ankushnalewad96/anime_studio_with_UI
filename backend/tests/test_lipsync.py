from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline.backends.workflows import wan22_s2v_graph

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def test_s2v_graph():
    g, node = wan22_s2v_graph("p", "a.png", "v.wav", 832, 480, 200)
    assert g["s2v"]["inputs"]["length"] == 77 and g["audio"]["inputs"]["audio"] == "v.wav"
    assert node == "save"


def test_lipsync_flow():
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Lips"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        shots = c.get(f"/api/episodes/{eid}").json()["shots"]
        talk = {s["number"]: s["talking"] for s in shots if s["talking"]}
        assert talk.get(10) == "Ayane" and 1 not in talk  # Ayane speaks on screen; Yuto's narration does not
        ay = next(ch for ch in c.get(f"/api/projects/{p['id']}").json()["characters"] if ch["key"] == "AYANE")
        c.post(f"/api/characters/{ay['id']}/generate-master")
        s10 = next(s for s in shots if s["number"] == 10)
        c.post(f"/api/shots/{s10['id']}/images")
        assert c.post(f"/api/episodes/{eid}/voices", json={"shot_from": 10, "shot_to": 10}).json()["status"] == "done"
        j = c.post(f"/api/shots/{s10['id']}/lipsync").json()
        assert j["status"] == "done", j
        assert c.get(f"/api/shots/{s10['id']}/assets").json()  # still fine
        s10 = next(s for s in c.get(f"/api/episodes/{eid}").json()["shots"] if s["number"] == 10)
        assert s10["video_url"]

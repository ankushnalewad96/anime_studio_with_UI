from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline.assemble import audio_chain
from app.pipeline.sound import guess_mood

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def test_mood_and_chain():
    assert "sad" in guess_mood("alone on an empty platform, a single tear, rain")
    assert "hopeful" in guess_mood("cherry blossom spring morning, determined smile")
    f = audio_chain(True, 10.0, fx_in="3:a")
    assert "[3:a]amix" in f and f.endswith("[aout]")
    assert audio_chain(False, 10.0).endswith("[aout]")


def test_sound_flow():
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Sound"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        plan = c.get(f"/api/episodes/{eid}/sound").json()
        assert plan["scenes"] and all(s["mood"] for s in plan["scenes"])
        assert any("alarm" in x["text"] for x in plan["sfx"])
        r = c.patch(f"/api/episodes/{eid}/music", json={"scene": 1, "mood": "tense suspenseful, low strings"}).json()
        assert r["scenes"][0]["mood"].startswith("tense")
        j = c.post(f"/api/episodes/{eid}/sound").json()
        assert j["status"] == "done", j
        plan = c.get(f"/api/episodes/{eid}/sound").json()
        assert all(s["url"] for s in plan["scenes"]) and all(x["url"] for x in plan["sfx"])
        locs = c.get(f"/api/projects/{p['id']}").json()["locations"]
        assert any(loc["ambience_url"] for loc in locs)

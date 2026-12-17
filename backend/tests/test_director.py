"""The director pass: framing, camera, pacing and cuts for every shot, with a review step."""
from collections import Counter
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline.director import framing_in

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def test_framing_words():
    assert framing_in("Extreme close-up of his eyes") == "extreme close-up"
    assert framing_in("wide establishing shot of the campus gate") == "wide"
    assert framing_in("Yuto sits on the train") == ""


def test_director_plan_review_and_apply(tmp_path):
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Director"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        plan = c.get(f"/api/episodes/{eid}/director").json()
        assert plan["directed"] is False and plan["shots"]
        shots = plan["shots"]
        # Every scene after the first opens with a fade, and every shot has a reason in plain words
        for a, b in zip(shots, shots[1:]):
            if b["scene"] != a["scene"]:
                assert b["transition"] == "fade"
        assert all(s["reason"] for s in shots)
        # Never three in a row with the same camera move
        cams = [s["camera"] for s in shots]
        assert not any(cams[i] == cams[i + 1] == cams[i + 2] for i in range(len(cams) - 2))
        assert len(Counter(s["framing"] for s in shots)) >= 2

        # Edit one suggestion on the review screen, then apply
        first = dict(shots[0], framing="close-up", camera="orbit", hold=4)
        assert c.post(f"/api/episodes/{eid}/director",
                      json={"shots": [{**first, "camera": "fly"}]}).status_code == 400
        r = c.post(f"/api/episodes/{eid}/director", json={"shots": [first]}).json()
        assert r["changed"] == 1 and r["directed"]
        s1 = c.get(f"/api/episodes/{eid}").json()["shots"][0]
        assert s1["prompt"].startswith("Close-up, ") and s1["camera"] == "orbit" and s1["min_duration"] == 4
        # Applying again does not stack framing words
        c.post(f"/api/episodes/{eid}/director", json={"shots": [first]})
        assert c.get(f"/api/episodes/{eid}").json()["shots"][0]["prompt"].count("Close-up") == 1
        # Accept everything
        r = c.post(f"/api/episodes/{eid}/director", json={}).json()
        ep = c.get(f"/api/episodes/{eid}").json()
        assert ep["directed"] and any(s["transition"] == "fade" for s in ep["shots"])

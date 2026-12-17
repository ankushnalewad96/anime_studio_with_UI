from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline.locations import detect

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def test_detect():
    assert detect("slumped asleep in a seat of an empty Tokyo night train, wide shot") == "TRAIN"
    assert detect("sitting up in a narrow bed in a small Japanese dorm room") == "DORM"
    assert detect("extreme close-up of a watch, petals, dark background") == ""


def test_location_flow():
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Places"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        proj = c.get(f"/api/projects/{p['id']}").json()
        locs = {loc["key"]: loc for loc in proj["locations"]}
        assert {"TRAIN", "DORM", "AUDITORIUM"} <= set(locs)
        shots = c.get(f"/api/episodes/{eid}").json()["shots"]
        s1 = shots[0]
        assert s1["location"] == "TRAIN"
        j = c.post(f"/api/locations/{locs['TRAIN']['id']}/plate").json()
        assert j["status"] == "done", j
        assert next(x for x in c.get(f"/api/projects/{p['id']}").json()["locations"] if x["key"] == "TRAIN")["plate_url"]
        y30 = next(ch for ch in proj["characters"] if ch["key"] == "Y30")
        c.post(f"/api/characters/{y30['id']}/generate-master")
        c.post(f"/api/shots/{s1['id']}/images")
        a = c.get(f"/api/shots/{s1['id']}/assets").json()[0]
        assert "Location, always the same: Night train carriage" in a["meta"]["prompt"]
        # a shot can be set to no fixed place, and stays that way
        r = c.patch(f"/api/shots/{s1['id']}", json={"location": ""}).json()
        assert r["location"] == ""
        c.get(f"/api/projects/{p['id']}")
        assert c.get(f"/api/episodes/{eid}").json()["shots"][0]["location"] == ""
        assert c.patch(f"/api/shots/{s1['id']}", json={"location": "MOON"}).status_code == 400

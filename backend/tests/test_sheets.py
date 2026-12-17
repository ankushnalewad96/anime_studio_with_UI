"""Character sheets: locked details in every prompt, suggested sheets, front/side/back views."""
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline.sheets import shot_details, sheet_text, SUGGESTED

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


class C:
    def __init__(self, name, sheet):
        self.name, self.sheet = name, sheet


def test_sheet_text():
    t = sheet_text("Yuto", SUGGESTED["Y18"])
    assert "180 cm tall" in t and "straight, defined nose" in t and "wearing beige" in t
    d = shot_details([C("Yuto", SUGGESTED["Y18"]), C("Nobody", {})])
    assert "small ears" in d and "wearing beige" not in d and "Nobody" not in d


def test_sheet_flow():
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Sheets"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        chars = {ch["key"]: ch for ch in c.get(f"/api/projects/{p['id']}").json()["characters"]}
        y = chars["Y18"]
        assert y["sheet"]["height_cm"] == "180"  # filled by itself on import
        r = c.post(f"/api/characters/{y['id']}/suggest-sheet").json()
        assert r["sheet"]["height_cm"] == "180" and not r["approved"]
        c.patch(f"/api/characters/{y['id']}", json={"approved": True})
        r = c.patch(f"/api/characters/{y['id']}", json={"sheet": {**r["sheet"], "height_cm": "178"}}).json()
        assert r["sheet"]["height_cm"] == "178" and not r["approved"]  # a changed sheet needs a new OK
        assert chars["STRANGER"]["sheet"]["outfit"].startswith("long charcoal")  # filled by itself on import
        assert c.post(f"/api/characters/{y['id']}/turnaround").status_code == 400  # no master yet
        c.post(f"/api/characters/{y['id']}/generate-master")
        j = c.post(f"/api/characters/{y['id']}/turnaround").json()
        assert j["status"] == "done", j
        y = next(ch for ch in c.get(f"/api/projects/{p['id']}").json()["characters"] if ch["key"] == "Y18")
        assert y["turnaround_url"]
        assert any(f["key"] == "nose" for f in c.get("/api/sheet-fields").json())
        # the sheet goes into the shot's picture prompt
        ep = c.get(f"/api/episodes/{eid}").json()
        shot = next(s for s in ep["shots"] if "Y18" in (s.get("refs") or []))
        c.post(f"/api/shots/{shot['id']}/images")
        assets = c.get(f"/api/shots/{shot['id']}/assets").json()
        assert "178 cm tall" in assets[0]["meta"]["prompt"]


def test_colour_chart_and_expressions():
    t = sheet_text("Ayane", SUGGESTED["AYANE"])
    assert "violet" in t and "#" not in t  # colour names go to the model, codes stay for people
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Expr"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        ay = next(ch for ch in c.get(f"/api/projects/{p['id']}").json()["characters"] if ch["key"] == "AYANE")
        assert "#7b5cc4" in ay["sheet"]["colors"]
        c.post(f"/api/characters/{ay['id']}/generate-master")
        assert c.post(f"/api/characters/{ay['id']}/expressions").json()["status"] == "done"
        ay = next(ch for ch in c.get(f"/api/projects/{p['id']}").json()["characters"] if ch["key"] == "AYANE")
        assert ay["expressions_url"]
        # a shot with Ayane alone uses her expression sheet as an extra reference
        shot = next(s for s in c.get(f"/api/episodes/{eid}").json()["shots"] if s.get("refs") == ["Ayane"])
        c.post(f"/api/shots/{shot['id']}/images")
        assert "violet" in c.get(f"/api/shots/{shot['id']}/assets").json()[0]["meta"]["prompt"]


def test_older_self_is_made_from_younger_face():
    from app.db import SessionLocal
    from app.models import Asset, Character

    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Ages"}).json()
        c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())})
        chars = {ch["key"]: ch for ch in c.get(f"/api/projects/{p['id']}").json()["characters"]}
        c.post(f"/api/characters/{chars['Y18']['id']}/generate-master")
        with SessionLocal() as db:  # pretend the 18-year-old face came from the GPU
            y18 = db.get(Character, chars["Y18"]["id"])
            a = db.get(Asset, y18.master_asset_id)
            a.meta = {**a.meta, "backend": "comfyui"}
            db.commit()
        c.post(f"/api/characters/{chars['Y30']['id']}/generate-master")
        with SessionLocal() as db:
            y30 = db.get(Character, chars["Y30"]["id"])
            prompt = db.get(Asset, y30.master_asset_id).meta["prompt"]
        assert "The exact same person as picture 1, now 12 years older" in prompt

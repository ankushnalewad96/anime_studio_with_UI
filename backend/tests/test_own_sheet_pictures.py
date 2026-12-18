"""Views and expressions made in another app (e.g. Meta AI) can be uploaded one box at a time."""
import io
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.models import Asset

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def _png(color) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (600, 1000), color).save(b, "PNG")
    return b.getvalue()


def test_upload_view_and_expression_boxes():
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Own"}).json()
        c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())})
        y = next(ch for ch in c.get(f"/api/projects/{p['id']}").json()["characters"] if ch["key"] == "Y18")
        # A face is needed first
        r = c.post(f"/api/characters/{y['id']}/sheet-picture?sheet=turnaround&slot=Side",
                   files={"file": ("s.png", _png((200, 0, 0)))})
        assert r.status_code == 400
        c.post(f"/api/characters/{y['id']}/master", files={"file": ("m.png", _png((90, 90, 90)))})
        r = c.post(f"/api/characters/{y['id']}/sheet-picture?sheet=turnaround&slot=side",
                   files={"file": ("s.png", _png((200, 0, 0)))})
        assert r.status_code == 200 and r.json()["turnaround_url"]
        r = c.post(f"/api/characters/{y['id']}/sheet-picture?sheet=turnaround&slot=Back",
                   files={"file": ("b.png", _png((0, 0, 200)))})
        r = c.post(f"/api/characters/{y['id']}/sheet-picture?sheet=expressions&slot=angry",
                   files={"file": ("a.png", _png((0, 200, 0)))})
        assert r.status_code == 200 and r.json()["expressions_url"]
        bad = c.post(f"/api/characters/{y['id']}/sheet-picture?sheet=expressions&slot=sleepy",
                     files={"file": ("a.png", _png((0, 200, 0)))})
        assert bad.status_code == 400 and "angry" in bad.json()["detail"]

        from app.db import SessionLocal
        from app.models import Character

        with SessionLocal() as db:
            ch = db.get(Character, y["id"])
            sheet = db.get(Asset, ch.turnaround_asset_id)
            views = [m["view"] for m in sheet.meta["cells"]]
            assert views == ["Side", "Back"]  # the earlier upload was kept
            assert sheet.meta["from_master"] == ch.master_asset_id

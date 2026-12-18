"""Making a character again keeps the face you approved; the retired toy-like look falls back to donghua."""
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.models import Project
from app.pipeline import generate
from app.pipeline.looks import LOOKS, get_look
from app.pipeline.sheets import identity_text

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def test_soft3d_is_gone_and_donghua_is_default():
    assert "soft3d" not in LOOKS
    assert get_look(Project(name="x", look="soft3d")) is LOOKS["donghua"]
    assert get_look(Project(name="x", look="")) is LOOKS["donghua"]
    assert "pixar" in LOOKS["donghua"]["negative"] and "toy" in LOOKS["donghua"]["negative"]


def test_ethnicity_is_spelled_out():
    t = identity_text({"ethnicity": "Japanese", "age": "18"})
    assert "Japanese person with natural Japanese facial features (East Asian features)" in t


def test_generate_again_keeps_the_approved_face(monkeypatch):
    monkeypatch.setattr(generate, "is_placeholder", lambda db, aid: False)
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Keep"}).json()
        assert p["look"] == "donghua"
        c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())})
        y18 = next(ch for ch in c.get(f"/api/projects/{p['id']}").json()["characters"] if ch["key"] == "Y18")
        c.post(f"/api/characters/{y18['id']}/generate-master")
        first = c.get(f"/api/projects/{p['id']}").json()
        y18 = next(ch for ch in first["characters"] if ch["key"] == "Y18")
        approved_id = y18["master_asset_id"]
        assert not y18["has_approved_face"]
        c.patch(f"/api/characters/{y18['id']}", json={"approved": True})
        # Making it again uses the approved face as picture 1
        c.post(f"/api/characters/{y18['id']}/generate-master")
        masters = c.get(f"/api/characters/{y18['id']}/masters").json()
        assert masters[0]["meta"].get("kept_face_of") == approved_id
        assert "exact same person as picture 1" in masters[0]["meta"]["prompt"]
        ch = next(x for x in c.get(f"/api/projects/{p['id']}").json()["characters"] if x["key"] == "Y18")
        assert ch["has_approved_face"] and ch["approved_face_url"]
        # "New face" ignores it
        c.post(f"/api/characters/{y18['id']}/generate-master", json={"new_face": True})
        assert "kept_face_of" not in c.get(f"/api/characters/{y18['id']}/masters").json()[0]["meta"]


def test_place_pictures_have_no_people(monkeypatch):
    from app.pipeline import quality

    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Plates"}).json()
        c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())})
        loc = c.get(f"/api/projects/{p['id']}").json()["locations"][0]
        c.post(f"/api/locations/{loc['id']}/plate")
        a = [x for x in c.get(f"/api/projects/{p['id']}").json()["locations"] if x["id"] == loc["id"]][0]
        assert a["plate_url"]
    from app.db import SessionLocal
    from app.models import Asset

    with SessionLocal() as db:
        prompt = db.query(Asset).filter(Asset.kind == "location").order_by(Asset.id.desc()).first().meta["prompt"]
    assert "no people" in prompt and "jewel" not in prompt and "faces" not in prompt
    # A plate with a face in it fails the check, so it is made again
    monkeypatch.setattr(generate, "face_features", lambda path: [object()])
    monkeypatch.setattr(generate, "check_image", lambda path: quality.Check())
    assert generate.check_plate(Path("x.png")).problems == ["a person is in the place picture"]


def test_old_place_pictures_are_remade(monkeypatch):
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Old plates"}).json()
        c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())})
        n = len(c.get(f"/api/projects/{p['id']}").json()["locations"])
        assert len(c.post(f"/api/projects/{p['id']}/plates").json()) == n  # all missing
        monkeypatch.setattr(generate, "is_placeholder", lambda db, aid: False)
        assert c.post(f"/api/projects/{p['id']}/plates").json() == []  # all new: nothing to do
        assert len(c.post(f"/api/projects/{p['id']}/plates?redo=true").json()) == n


def test_toy_pictures_are_never_a_face_reference():
    from app.models import Asset
    from app.pipeline.quality import BIG_HEAD, face_to_body

    assert generate.is_toy_picture(Asset(path="x", meta={"prompt": "Yuto, high-quality soft 3D animated film still"}))
    assert not generate.is_toy_picture(Asset(path="x", meta={"prompt": "Yuto, premium Chinese 3D donghua drama"}))
    assert face_to_body(150, 1000) > BIG_HEAD > face_to_body(100, 1000)  # chibi head fails, real adult passes


def test_close_up_is_not_a_full_body_view(tmp_path):
    import numpy as np
    from PIL import Image

    from app.pipeline import quality

    grey = np.full((1344, 768, 3), 200, np.uint8)
    close = grey.copy(); close[:, 100:600] = 30          # dark coat from top edge to bottom edge
    whole = grey.copy(); whole[120:1250, 250:520] = 30    # a standing figure with space above and below
    Image.fromarray(close).save(tmp_path / "c.png"); Image.fromarray(whole).save(tmp_path / "w.png")
    assert "close-up" in generate._framed(quality.Check(), tmp_path / "c.png").problems[0]
    assert generate._framed(quality.Check(), tmp_path / "w.png").ok
    assert generate._framed(quality.Check(), tmp_path / "c.png", full_body=False).ok


def test_upright_pictures_are_not_cropped_to_16_9(monkeypatch):
    monkeypatch.setattr(generate, "runtime_value", lambda db, k: True if k == "upscale" else None)
    w, h = generate.upscale_size(None, generate.TURN_SIZE)
    assert h > w and abs(w / h - 768 / 1344) < 0.01  # same upright shape, only bigger
    assert generate.upscale_size(None, (1664, 928)) == (1920, 1080)  # 16:9 shots still fill the video


def test_saved_settings_are_read_back_instantly():
    with TestClient(app) as c:
        c.put("/api/system/settings", json={"image_model": "qwen", "video_model": "14b_smart",
                                            "voice_url": "https://pod-8000.example"})
        try:
            v = c.get("/api/system/settings").json()
            assert v["image_model"] == "qwen" and v["video_model"] == "14b_smart"
            assert v["voice_url"] == "https://pod-8000.example"
            assert v["comfyui_password"] in (True, False)  # passwords are never sent back
        finally:
            c.put("/api/system/settings", json={"image_model": "klein4b", "video_model": "5b", "voice_url": None})


def test_portrait_is_not_a_full_body_view(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image

    from app.pipeline import quality

    a = np.full((1344, 768, 3), 200, np.uint8)
    a[200:1150, 250:520] = 30
    Image.fromarray(a).save(tmp_path / "p.png")
    monkeypatch.setattr(quality, "face_boxes", lambda p: [(300, 150, 250, 330)])  # face 25% of the height
    assert "face too big" in generate._framed(quality.Check(), tmp_path / "p.png").problems[0]
    monkeypatch.setattr(quality, "face_boxes", lambda p: [(350, 150, 90, 110)])   # face 8%: whole body
    assert generate._framed(quality.Check(), tmp_path / "p.png").ok


def test_klein_pictures_are_asked_for_3d(monkeypatch):
    from app.pipeline import generate as g

    seen = {}

    class Fake:
        def upload_image(self, p, mime="image/png"):
            return "r.png"

        def model_files(self, *a):
            return []

        def run(self, graph, out, on_tick=None, timeout_s=None):
            seen["prompt"] = graph["pos"]["inputs"]["text"]
            import io

            from PIL import Image
            b = io.BytesIO()
            Image.new("RGB", (64, 64)).save(b, "PNG")
            return [("x.png", b.getvalue())]

    monkeypatch.setattr(g, "comfy_client", lambda db, url: Fake())
    monkeypatch.setattr(g, "runtime_value", lambda db, k: {"gen_backend": "comfyui", "image_model": "klein4b"}.get(k))
    monkeypatch.setattr(g, "_server", lambda db, kind: "http://x")
    g.generate_image(None, Project(name="x", look="donghua"), "Yuto smiles, 2D anime drawing", [], "t", 1, "l")
    assert seen["prompt"].startswith("High-detail 3D CG render") and "2D anime drawing" not in seen["prompt"]

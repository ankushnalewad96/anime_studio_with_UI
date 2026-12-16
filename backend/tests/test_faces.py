"""Trained faces: training flow against a fake pod, backup on the PC, re-upload to a new pod."""
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app import storage
from app.db import SessionLocal, init_db
from app.models import Asset, Character, Project
from app.pipeline import faces
from app.pipeline.backends.workflows import qwen_edit_graph
from app.pipeline.quality import Check

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "voice_server"))


def test_graph_uses_trained_faces():
    g, _ = qwen_edit_graph("p", ["a.png"], 1664, 928, loras=[("s1_y18_face.safetensors", 0.9)])
    assert g["face0"]["inputs"]["lora_name"] == "s1_y18_face.safetensors"
    assert g["ksampler"]["inputs"]["model"] == ["face0", 0]


def test_trainer_config_is_valid_yaml(tmp_path):
    yaml = pytest.importorskip("yaml")
    import trainer

    class B:
        name, rank, steps = "s1_y18_face", 16, 1500
    cfg = yaml.safe_load(trainer._config(B, tmp_path))
    proc = cfg["config"]["process"][0]
    assert proc["model"]["arch"] == "qwen_image_edit_plus" and proc["train"]["steps"] == 1500
    assert proc["datasets"][0]["control_path"] == [str(tmp_path / "control")]


@pytest.fixture
def char():
    init_db()
    db = SessionLocal()
    p = Project(name="Faces")
    db.add(p)
    db.flush()
    rel, out = storage.new_path(f"projects/{p.id}/characters", ".png")
    Image.fromarray(np.random.default_rng(3).integers(0, 255, (256, 256, 3)).astype(np.uint8)).save(out)
    a = Asset(project_id=p.id, kind="master", path=rel, meta={})
    db.add(a)
    db.flush()
    c = Character(project_id=p.id, key="Y18", name="Yuto at 18", master_asset_id=a.id, approved=True, sheet={})
    db.add(c)
    db.commit()
    yield db, c
    db.close()


def test_train_downloads_and_reuploads(char, monkeypatch, tmp_path):
    db, c = char
    calls = []
    states = iter(["running", "done"])

    class R:
        def __init__(self, data=None, body=b""):
            self._d, self.ok, self.status_code, self.body = data, True, 200, body

        def json(self):
            return self._d

        def raise_for_status(self):
            pass

        def iter_content(self, n):
            yield b"LORA-BYTES"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    def fake_call(db_, method, path, timeout=0, **kw):
        calls.append((method, path))
        if path == "/train":
            assert len(kw["json"]["samples"]) >= faces.MIN_GOOD and kw["json"]["trigger"] == "sksy18"
            return R({"status": "running"})
        st = next(states)
        return R({"status": st, "step": 750, "total": 1500, "file": "s%d_y18_face.safetensors" % c.project_id})

    def fake_gen(db_, project, prompt, refs, folder, seed, label, on_tick=None, **kw):
        rel, out = storage.new_path(folder, ".png")
        Image.fromarray(np.random.default_rng(seed).integers(0, 255, (128, 128, 3)).astype(np.uint8)).save(out)
        return rel

    import app.pipeline.generate as gen
    monkeypatch.setattr(gen, "generate_image", fake_gen)
    monkeypatch.setattr(faces, "check_image", lambda p, m=None: Check())
    monkeypatch.setattr(faces, "_call", fake_call)
    monkeypatch.setattr(faces, "voice_server", lambda db_: ("http://pod:8000", "pw"))
    monkeypatch.setattr(faces.time, "sleep", lambda s: None)
    monkeypatch.setattr(faces.requests, "get", lambda *a, **k: R())
    import app.pipeline.dub as dub
    monkeypatch.setattr(dub, "free_comfyui", lambda db_: None)

    file = faces.train(db, c, lambda f, m="": None, None)
    assert c.lora_status == "ready" and c.lora_file == file
    assert storage.abs_path(c.lora_local).read_bytes() == b"LORA-BYTES"  # backup on this PC

    # A new pod without the file: it is uploaded again from the PC backup
    put = []
    monkeypatch.setattr(faces.requests, "put", lambda url, data=None, headers=None, timeout=0: (put.append(url), R())[1])

    class Client:
        base = "http://pod:8188"

        def model_files(self, node, field):
            return []

    assert faces.ensure_on_pod(db, Client(), [c]) == [(file, 0.9)]
    assert put and put[0].endswith(f"/loras/{file}")

    class Client2(Client):
        def model_files(self, node, field):
            return [file]

    put.clear()
    assert faces.ensure_on_pod(db, Client2(), [c]) == [(file, 0.9)] and not put

"""The pod's voice server accepts the app's JSON bodies (they were answered with 422 before)."""
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_models_fetch_and_train_accept_json(tmp_path, monkeypatch):
    monkeypatch.setenv("COMFY_LORA_DIR", str(tmp_path / "loras"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "voice_server"))
    import importlib

    import trainer
    trainer = importlib.reload(trainer)
    monkeypatch.setattr(trainer, "_download", lambda url, dest: (dest.parent.mkdir(parents=True, exist_ok=True),
                                                                 dest.write_bytes(b"x")))
    app = FastAPI()
    app.include_router(trainer.make_router(lambda: None, lambda: None))
    c = TestClient(app)
    r = c.post("/models/fetch", json={"folder": "checkpoints", "filename": "a.safetensors",
                                      "url": "https://huggingface.co/x/a.safetensors"})
    assert r.status_code == 200, r.text
    r = c.post("/train", json={"name": "bad name!", "trigger": "t", "master_b64": "", "samples": []})
    assert r.status_code == 400  # the body was read (it is the name that is wrong), not a 422

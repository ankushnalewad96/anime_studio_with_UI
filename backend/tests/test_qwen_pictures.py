"""Qwen-Image-Edit pictures on the rented GPU, with Real-ESRGAN sharpening."""
from pathlib import Path

from PIL import Image

from app.db import SessionLocal, init_db
from app.models import Project, Setting
from app.pipeline import generate
from app.pipeline.backends.workflows import qwen_edit_graph


class FakeClient:
    graphs: list = []

    def __init__(self, url, password=None):
        self.url, self.password = url, password

    def upload_image(self, p):
        return Path(p).name

    def model_files(self, node, field):
        return ["RealESRGAN_x4plus.safetensors"]

    def run(self, graph, out_node, on_tick=None, timeout_s=None):
        FakeClient.graphs.append((self.url, self.password, graph))
        import io
        buf = io.BytesIO()
        Image.new("RGB", (64, 36), (10, 20, 30)).save(buf, "PNG")
        return [("x.png", buf.getvalue())]


def _set(db, **kv):
    for k, v in kv.items():
        row = db.get(Setting, k)
        if row is None:
            db.add(Setting(key=k, value=v))
        else:
            row.value = v
    db.commit()


def test_qwen_graph_shape():
    g, out = qwen_edit_graph("p", ["a.png", "b.png"], 1664, 928, fast=False, upscale_to=(1920, 1080))
    assert g["enc_pos"]["inputs"]["image2"] == ["load1", 0] and "image3" not in g["enc_pos"]["inputs"]
    assert g["ksampler"]["inputs"]["cfg"] == 4.0 and g["ksampler"]["inputs"]["steps"] == 20
    assert g[out]["inputs"]["images"] == ["up_size", 0]
    g, _ = qwen_edit_graph("p", [], 1664, 928, fast=True)
    assert g["ksampler"]["inputs"]["steps"] == 4 and g["ksampler"]["inputs"]["model"] == ["lora", 0]
    for nid, n in g.items():
        for v in n["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                assert v[0] in g, (nid, v)


def test_qwen_runs_on_rented_gpu(monkeypatch, tmp_path):
    monkeypatch.setattr(generate, "comfy_client", lambda db, url: FakeClient(url, generate.server_password(db, url)))
    init_db()
    pod = "https://pod-8188.proxy.runpod.net"
    with SessionLocal() as db:
        try:
            _set(db, gen_backend="comfyui", image_model="qwen", comfyui_video_urls=pod,
                 comfyui_video_password="secret-pass-123", low_vram=True,
                 comfyui_urls="http://host.docker.internal:8188")
            proj = Project(name="Q")
            db.add(proj)
            db.commit()
            ref = tmp_path / "y18.png"
            Image.new("RGB", (32, 32)).save(ref)
            generate.generate_image(db, proj, "Yuto in a classroom", [ref], "test", 5, "A", ref_labels=["Yuto"])
            url, pw, g = FakeClient.graphs[-1]
            assert url == pod and pw == "secret-pass-123"
            assert g["unet"]["inputs"]["unet_name"].startswith("qwen_image_edit_2511")
            assert "Picture 1 is Yuto" in g["enc_pos"]["inputs"]["prompt"]
            assert g["latent"]["inputs"]["width"] == 1664 and "up" in g

            # without a rented GPU, a 6 GB PC gets a clear message instead of a very slow run
            _set(db, comfyui_video_urls="")
            try:
                generate.generate_image(db, proj, "x", [], "test", 5, "A")
            except generate.UserFacingError as e:
                assert "24 GB" in str(e)
            else:
                raise AssertionError("expected a message")
        finally:
            _set(db, gen_backend="mock", image_model="klein4b", comfyui_video_urls="", comfyui_video_password="",
                 low_vram=False)

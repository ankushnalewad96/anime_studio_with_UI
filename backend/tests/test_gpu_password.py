"""Rented GPU (RunPod) with a password: it is sent to ComfyUI and never shown in the browser."""
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.pipeline.backends.comfyui import ComfyClient
from app.pipeline.generate import comfy_client


def test_password_saved_hidden_and_used():
    pod = "https://abc123-8188.proxy.runpod.net"
    with TestClient(app) as c:
        try:
            r = c.put("/api/system/settings", json={"comfyui_video_urls": pod, "comfyui_video_password": "very-secret-pass"})
            assert r.status_code == 200
            assert "very-secret-pass" not in r.text and r.json()["comfyui_video_password"] is True
            info = c.get("/api/system").json()
            assert info["has_video_password"] and not info["has_password"]
            assert "very-secret-pass" not in str(info)
            with SessionLocal() as db:
                assert comfy_client(db, pod).headers == {"Authorization": "Bearer very-secret-pass"}
                assert comfy_client(db, "http://host.docker.internal:8188").headers == {}
            # empty string removes it
            c.put("/api/system/settings", json={"comfyui_video_password": ""})
            assert not c.get("/api/system").json()["has_video_password"]
        finally:
            c.put("/api/system/settings", json={"comfyui_video_urls": None, "comfyui_video_password": ""})


def test_wrong_password_message():
    import requests

    from app.pipeline.backends import comfyui

    r = requests.Response()
    r.status_code = 401
    try:
        comfyui._check_auth(r, "https://x-8188.proxy.runpod.net")
    except comfyui.ComfyError as e:
        assert "password" in str(e)
    else:
        raise AssertionError("expected an error")
    assert ComfyClient("http://a", password="p").headers["Authorization"] == "Bearer p"


def test_model_list_formats():
    from app.pipeline.backends.comfyui import combo_options

    old = {"UNETLoader": {"input": {"required": {"unet_name": [["a.safetensors"], {}]}}}}
    new = {"UpscaleModelLoader": {"input": {"required": {
        "model_name": ["COMBO", {"options": ["RealESRGAN_x4plus.safetensors"]}]}}}}
    assert combo_options(old, "UNETLoader", "unet_name") == ["a.safetensors"]
    assert combo_options(new, "UpscaleModelLoader", "model_name") == ["RealESRGAN_x4plus.safetensors"]
    assert combo_options({}, "UpscaleModelLoader", "model_name") == []

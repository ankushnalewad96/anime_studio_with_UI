"""Clips with strong motion: hybrid 14B mode, living prompts, HD size, dropped GPU jobs."""
import pytest

from app.models import Project
from app.pipeline.backends import comfyui
from app.pipeline.backends.workflows import wan22_14b_graph
from app.pipeline.generate import compose_video_prompt


def _links_ok(g):
    for nid, n in g.items():
        for v in n["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                assert v[0] in g, (nid, v)


def test_hybrid_keeps_full_quality_motion_pass():
    g, _ = wan22_14b_graph("p", "a.png", 1280, 720, 81, 16, steps=20, seed=1, mode="hybrid")
    assert "lora_hi" not in g and "lora_lo" in g
    hi, lo = g["k_hi"]["inputs"], g["k_lo"]["inputs"]
    assert hi["steps"] == 8 and hi["cfg"] == 3.5 and hi["end_at_step"] == 4
    assert lo["steps"] == 4 and lo["cfg"] == 1.0 and lo["start_at_step"] == 2
    assert g["cond"]["inputs"]["width"] == 1280 and g["cond"]["inputs"]["height"] == 720
    _links_ok(g)
    g, _ = wan22_14b_graph("p", "a.png", 832, 480, 81, 16, mode="full")
    assert "lora_hi" not in g and "lora_lo" not in g and g["shift_hi"]["inputs"]["shift"] == 8.0


def test_video_prompt_never_asks_for_a_frozen_shot():
    p = compose_video_prompt(Project(name="x", video_style=""),
                             "slow push-in toward him, ceiling lights flicker, he does not move.")
    assert "does not move" not in p and "stable camera" not in p and "slow push-in" not in p
    assert "breathes, blinks" in p
    p = compose_video_prompt(Project(name="x", video_style="3D donghua, stable camera"), "she smiles")
    assert "stable camera" not in p


def test_dropped_job_stops_instead_of_waiting(monkeypatch):
    class R:
        def __init__(self, data):
            self.status_code, self._d = 200, data

        def json(self):
            return self._d

    def fake_get(url, **kw):
        return R({"queue_running": [], "queue_pending": []} if url.endswith("/queue") else {})

    t = [0.0]
    monkeypatch.setattr(comfyui.requests, "get", fake_get)
    monkeypatch.setattr(comfyui.time, "sleep", lambda s: t.__setitem__(0, t[0] + s))
    monkeypatch.setattr(comfyui.time, "time", lambda: t[0])
    c = comfyui.ComfyClient("http://x")
    states = []
    with pytest.raises(comfyui.ComfyError, match="dropped this job"):
        c.wait("abc", timeout_s=600, on_tick=lambda e, s="": states.append(s))
    assert t[0] < 120 and "gone" in states


def test_stop_jobs():
    from fastapi.testclient import TestClient

    from app.db import SessionLocal
    from app.main import app
    from app.models import Job

    with TestClient(app) as c:
        db = SessionLocal()
        j = Job(type="render_episode", params={}, queue="cpu", status="queued")
        k = Job(type="voices", params={}, queue="cpu", status="running")
        db.add_all([j, k])
        db.commit()
        r = c.post(f"/api/jobs/{j.id}/cancel").json()
        assert r["status"] == "cancelled"
        assert c.post(f"/api/jobs/{j.id}/cancel").status_code == 400
        assert c.post("/api/jobs/cancel-all").json()["cancelled"] >= 1
        db.refresh(k)
        assert k.status == "cancelled"
        assert c.post(f"/api/jobs/{k.id}/retry").status_code == 200
        db.close()


def test_every_shot_gets_a_clip_and_new_pictures_get_new_clips():
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.main import app

    pack = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Motion"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", pack.read_bytes())}).json()["episode_id"]
        for ch in c.get(f"/api/projects/{p['id']}").json()["characters"]:
            c.post(f"/api/characters/{ch['id']}/generate-master")
        c.put("/api/system/settings", json={"clip_mode": "ai"})
        try:
            ep = c.get(f"/api/episodes/{eid}").json()
            still = next(s for s in ep["shots"] if not s["animate"] and not s["reuse_of"])
            n = still["number"]
            c.post(f"/api/episodes/{eid}/produce", json={"shot_from": n, "shot_to": n})
            s1 = next(s for s in c.get(f"/api/episodes/{eid}").json()["shots"] if s["number"] == n)
            assert s1["video_url"], "a Still shot should get a gentle AI clip too"
            c.post(f"/api/episodes/{eid}/produce", json={"shot_from": n, "shot_to": n, "redo_images": True})
            s2 = next(s for s in c.get(f"/api/episodes/{eid}").json()["shots"] if s["number"] == n)
            assert s2["video_url"] and s2["video_url"] != s1["video_url"]
        finally:
            c.put("/api/system/settings", json={"clip_mode": "ai"})


def test_donghua_look_replaces_cartoon_style():
    from app.pipeline.backends.workflows import qwen_edit_graph
    from app.pipeline.generate import compose_image_prompt

    shot = ("Yuto at 30 asleep on a night train, wide shot, full 3D CGI animation render, Chinese 3D donghua "
            "style, Unreal Engine look, smooth stylized 3D skin, volumetric cinematic lighting, not real photo")
    p = compose_image_prompt(Project(name="x", style_suffix="", look="donghua"), shot)
    assert p.startswith("Yuto at 30 asleep on a night train, wide shot,")
    assert "stylized" not in p and "ideal human proportions" in p
    # No look (or the retired Soft 3D look) now also gets the donghua look, never the pack's cartoon words
    assert "Unreal Engine" not in compose_image_prompt(Project(name="x", style_suffix="", look=""), shot)
    g, _ = qwen_edit_graph("p", ["a.png"], 1664, 928, negative="pixar style")
    assert g["enc_neg"]["inputs"]["prompt"] == "pixar style"


def test_look_setting_api():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Look"}).json()
        assert c.patch(f"/api/projects/{p['id']}", json={"look": "donghua"}).json()["look"] == "donghua"
        assert c.patch(f"/api/projects/{p['id']}", json={"look": "nope"}).status_code == 400
        assert any(x["key"] == "donghua" for x in c.get("/api/looks").json())


def test_smooth_clip(tmp_path):
    import subprocess

    from app.pipeline.assemble import _fps, smooth_clip

    src = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=16", "-t", "1",
                    "-pix_fmt", "yuv420p", str(src)], check=True)
    out = smooth_clip(src, 30)
    assert out != src and abs(_fps(out) - 30) < 0.5
    assert smooth_clip(src, 30) == out  # done once, then reused
    assert smooth_clip(out, 30) == out  # already smooth


def test_comfy_failure_text():
    from app.pipeline.backends.comfyui import _failure_text

    assert "stopped" in _failure_text({"messages": [["execution_interrupted", {}]]})
    assert "out of memory" in _failure_text({"messages": [["execution_error", {"exception_message": "CUDA out of memory"}]]})
    assert "without a reason" in _failure_text({"messages": []})
    assert "KSampler" in _failure_text({"messages": [["execution_error", {"node_type": "KSampler", "exception_message": "x"}]]})

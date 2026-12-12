"""Fight shots: action prompts, start/end poses, Wan 2.2 14B graph, punchy editing."""
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.models import Shot
from app.pipeline.backends.workflows import wan22_14b_graph
from app.pipeline.generate import is_action
from app.importers.production_pack import parse_production_pack

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def test_action_detection():
    assert is_action(Shot(prompt="Yuto blocks a punch in the alley", motion_prompt="", action=None))
    assert not is_action(Shot(prompt="a quiet classroom", motion_prompt="camera pushes in", action=None))
    assert not is_action(Shot(prompt="he throws a punch", motion_prompt="", action=False))
    assert is_action(Shot(prompt="a quiet classroom", motion_prompt="", action=True))


def test_wan14b_graphs():
    g, out = wan22_14b_graph("p", "a.png", 832, 480, 81, 16, steps=20, seed=7)
    assert g["cond"]["class_type"] == "WanImageToVideo" and "lora_hi" not in g
    assert g["k_hi"]["inputs"]["end_at_step"] == 10 and g["k_lo"]["inputs"]["start_at_step"] == 10
    assert g["k_hi"]["inputs"]["cfg"] == 3.5 and g[out]["class_type"] == "SaveVideo"
    g, _ = wan22_14b_graph("p", "a.png", 832, 480, 81, 16, fast=True, end_image="b.png")
    assert g["cond"]["class_type"] == "WanFirstLastFrameToVideo"
    assert g["cond"]["inputs"]["end_image"] == ["img_end", 0]
    assert g["k_hi"]["inputs"]["steps"] == 4 and g["k_hi"]["inputs"]["cfg"] == 1.0
    assert g["shift_hi"]["inputs"]["model"] == ["lora_hi", 0]
    # every link points at a node that exists
    for nid, n in g.items():
        for v in n["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                assert v[0] in g, (nid, v)


def test_importer_end_pose():
    lines = PACK.read_text().splitlines()
    i = next(n for n, ln in enumerate(lines) if ln.startswith(("Motion:", "Still:")))
    lines[i + 1:i + 1] = ["End pose: the fist lands on his jaw", "Action: yes"]
    pack = parse_production_pack("\n".join(lines))
    first = pack.shots[0]
    assert first.end_prompt == "the fist lands on his jaw" and first.action is True
    assert all(s.end_prompt == "" and s.action is None for s in pack.shots[1:])


def test_fight_shot_end_to_end():
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Fight"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        for ch in c.get(f"/api/projects/{p['id']}").json()["characters"]:
            c.post(f"/api/characters/{ch['id']}/generate-master")
        ep = c.get(f"/api/episodes/{eid}").json()
        s1 = ep["shots"][0]
        r = c.patch(f"/api/shots/{s1['id']}", json={
            "action": True, "end_prompt": "his fist lands on the jaw, head snaps sideways", "animate": True,
            "motion_prompt": "he lunges forward and throws a fast right hook, impact"})
        assert r.json()["action"] and r.json()["end_prompt"]
        c.put("/api/system/settings", json={"clip_mode": "ai", "video_model": "14b_smart"})
        try:
            j = c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 1, "shot_to": 1, "redo_images": True}).json()
            assert j["status"] == "done"
            jobs = c.get("/api/jobs", params={"episode_id": eid}).json()
            assert not [x for x in jobs if x["status"] == "failed"], [x["error"] for x in jobs if x["status"] == "failed"]
            shot = c.get(f"/api/episodes/{eid}").json()["shots"][0]
            assets = {a["id"]: a for a in c.get(f"/api/shots/{shot['id']}/assets").json()}
            a, b = (assets[i] for i in shot["selected_images"])
            assert a["meta"]["pose"] == "start" and b["meta"]["pose"] == "end"
            assert "dynamic mid-action pose" in a["meta"]["prompt"] and "fist lands" in b["meta"]["prompt"]
            assert shot["video_url"]
            info = c.get("/api/system").json()
            assert info["video_model"] == "14b_smart"
        finally:
            c.put("/api/system/settings", json={"video_model": "5b"})

"""Runs the whole pipeline for Episode 1 shots 1-8 with the mock generator and
silent voices: import -> masters -> pictures -> clips -> voices -> edit -> Short."""
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def _probe(path: Path) -> tuple[int, int, float]:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "csv=p=0:s=,", str(path)],
                         capture_output=True, text=True, check=True).stdout.split()
    w, h = out[0].split(",")[:2]
    return int(w), int(h), float(out[-1].strip(","))


def test_episode_slice_and_short():
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Test series"}).json()
        r = c.post(f"/api/projects/{p['id']}/import", files={"file": ("pack.md", PACK.read_bytes())})
        assert r.status_code == 200, r.text
        eid = r.json()["episode_id"]
        proj = c.get(f"/api/projects/{p['id']}").json()
        for ch in proj["characters"]:
            if ch["key"] != "STRANGER":
                j = c.post(f"/api/characters/{ch['id']}/generate-master").json()
                assert j["status"] == "done", j

        assert c.post(f"/api/episodes/{eid}/sound").json()["status"] == "done"  # music, room sound, effects
        j = c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 1, "shot_to": 8}).json()
        assert j["status"] == "done", j
        jobs = c.get("/api/jobs", params={"episode_id": eid}).json()
        failed = [x for x in jobs if x["status"] == "failed"]
        assert not failed, failed
        ep = c.get(f"/api/episodes/{eid}").json()
        shot1 = ep["shots"][0]
        assert len(shot1["selected_urls"]) == 2 and shot1["video_url"]
        assert ep["renders"], "no render produced"
        # The director ran first: scene 2 opens with a fade through black
        assert ep["directed"] and any(s["transition"] == "fade" for s in ep["shots"][:8])
        root = get_settings().data_dir
        video = root / ep["renders"][0]["url"].removeprefix("/files/")
        w, h, dur = _probe(video)
        assert (w, h) == (1920, 1080)
        assert dur > 15
        srt = root / ep["renders"][0]["meta"]["srt"]
        assert "At thirty years old" in srt.read_text()

        # A Short made of shots that are already done
        s = c.post(f"/api/episodes/{eid}/shorts",
                   json={"title": "Test short", "shot_numbers": [1, 2, 3], "end_text": "Full episode on the channel"}).json()
        j = c.post(f"/api/shorts/{s['id']}/render").json()
        assert j["status"] == "done", j
        w, h, dur = _probe(root / j["result"]["video"])
        assert (w, h) == (1080, 1920)

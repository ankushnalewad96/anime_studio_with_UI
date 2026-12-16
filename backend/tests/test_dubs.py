"""Dubbed languages: translate (fake voice server), voices, dubbed video and YouTube audio track."""
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline import dub
from app.pipeline.dub import voice_for
from app.pipeline.subtitles import chunk_words

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"

FAKE = {"zh": "我回到了十八岁。", "hi": "मैं फिर से अठारह साल का हो गया।"}


def fake_translate(db, lines, target, context):
    assert "Characters:" in context
    return [{"id": x["id"], "text": x["text"] if target == "en" else FAKE[target], "emotion": "tired, quiet"}
            for x in lines]


def test_default_voices():
    assert voice_for(None, "Yuto", "en") == {"speaker": "Aiden", "engine": "qwen", "gender": "male"}
    assert voice_for(None, "Ayane", "hi")["speaker"] == "Divya"
    assert voice_for(None, "Ayane", "hi")["engine"] == "indic"
    assert voice_for(None, "Stranger", "te")["speaker"] == "Prakash"  # unknown: first male voice
    assert chunk_words("三十岁那年，我死在了回家的末班车上。") == [["三十岁那年，"], ["我死在了回家的末班车上。"]]


def test_dub_episode(monkeypatch):
    monkeypatch.setattr(dub, "translate", fake_translate)
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"name": "Dub"}).json()
        eid = c.post(f"/api/projects/{p['id']}/import", files={"file": ("p.md", PACK.read_bytes())}).json()["episode_id"]
        r = c.patch(f"/api/projects/{p['id']}", json={"languages": ["zh", "hi"]})
        assert r.json()["languages"] == ["zh", "hi"]
        for ch in c.get(f"/api/projects/{p['id']}").json()["characters"]:
            c.post(f"/api/characters/{ch['id']}/generate-master")
        j = c.post(f"/api/episodes/{eid}/produce", json={"shot_from": 1, "shot_to": 3, "animate": False}).json()
        assert j["status"] == "done"
        # pretend a voice server is set, so voices go through synthesize_line (silent backend in tests)
        c.put("/api/system/settings", json={"voice_url": "http://voice.test:8000", "voice_password": "pw-123456789"})
        try:
            j = c.post(f"/api/episodes/{eid}/dub", json={"shot_from": 1, "shot_to": 3, "langs": ["zh", "hi"]}).json()
            assert j["status"] == "done", j
            jobs = c.get("/api/jobs", params={"episode_id": eid}).json()
            failed = [x for x in jobs if x["status"] == "failed"]
            assert not failed, [(x["type"], x["error"]) for x in failed]
            ep = c.get(f"/api/episodes/{eid}").json()
            langs = {r["meta"].get("lang"): r for r in ep["renders"] if r["meta"].get("format") in ("16:9", "audio")}
            assert {"zh", "hi"} <= set(langs)
            audio = [r for r in ep["renders"] if r["meta"].get("format") == "audio"]
            assert len(audio) == 2 and all(r["url"].endswith(".m4a") for r in audio)
            en = [r for r in ep["renders"] if r["meta"].get("lang") in (None, "en") and r["meta"].get("format") == "16:9"]
            assert abs(audio[0]["meta"]["duration"] - en[0]["meta"]["duration"]) < 0.05  # fits the English video

            rows = c.get(f"/api/episodes/{eid}/dubs", params={"lang": "hi"}).json()
            first = next(x for x in rows if x["shot_number"] <= 3)
            assert first["text"] == FAKE["hi"] and first["audio_url"]
            # edit by hand: kept on re-translate, recording cleared
            c.patch(f"/api/lines/{first['line_id']}/dub/hi", json={"text": "मेरा अपना अनुवाद"})
            c.post(f"/api/episodes/{eid}/translate", json={"shot_from": 1, "shot_to": 3, "lang": "hi", "redo": True})
            row = next(x for x in c.get(f"/api/episodes/{eid}/dubs", params={"lang": "hi"}).json()
                       if x["line_id"] == first["line_id"])
            assert row["text"] == "मेरा अपना अनुवाद" and row["edited"] and row["audio_url"] is None
            info = c.get("/api/system").json()
            assert info["has_voice_password"] and "pw-123456789" not in str(info)
        finally:
            c.put("/api/system/settings", json={"voice_url": "", "voice_password": ""})

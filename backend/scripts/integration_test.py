"""Full-stack check with Postgres, Redis and real RQ worker processes
(the same setup as Docker Compose). Runs "Make everything" twice for shots 1-8
with mock pictures and silent voices, then checks that videos came out.

    DATABASE_URL=postgresql+psycopg://... REDIS_URL=redis://... python scripts/integration_test.py
"""
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.update(QUEUE_MODE="redis", GEN_BACKEND="mock", TTS_BACKEND="silent", USE_WHISPER="false")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

subprocess.run([sys.executable, "-m", "app.seed"], check=True)
workers = [subprocess.Popen([sys.executable, "-m", "app.worker", q]) for q in ("gpu", "cpu")]
try:
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        for i in range(1, 6):
            c.post(f"/api/characters/{i}/generate-master")
        for _ in range(2):
            c.post("/api/episodes/1/produce", json={"shot_from": 1, "shot_to": 8})
            for _ in range(200):
                time.sleep(3)
                jobs = c.get("/api/jobs?limit=200").json()
                if not [j for j in jobs if j["status"] in ("queued", "running")]:
                    break
        print(Counter((j["type"], j["status"]) for j in jobs))
        failed = [j for j in jobs if j["status"] == "failed"]
        renders = c.get("/api/episodes/1").json()["renders"]
        if failed or len(renders) != 2:
            for j in failed:
                print("FAILED", j["type"], j["error"][:300])
            sys.exit(f"integration test failed: {len(failed)} failed jobs, {len(renders)} renders")
        print("integration test passed")
finally:
    for w in workers:
        w.terminate()

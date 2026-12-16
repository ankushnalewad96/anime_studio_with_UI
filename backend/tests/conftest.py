import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="anime_studio_test_")
os.environ.update(
    DATA_DIR=_tmp,
    DATABASE_URL=f"sqlite:///{_tmp}/test.db",
    QUEUE_MODE="inline",
    GEN_BACKEND="mock",
    TTS_BACKEND="silent",
    USE_WHISPER="false",
    SMOOTH_MOTION="false",  # tested on its own in test_motion (slow on CPU)
)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

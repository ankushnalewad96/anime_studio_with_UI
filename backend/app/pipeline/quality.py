"""Automatic quality checks, so bad pictures and clips are remade without anyone looking.

Pictures: black / blank / blurry, and (when the face models are present) "does the face look like
the character's master picture". Clips: black, frozen (almost no motion) or blurry.

Face models (downloaded into the image by the Dockerfile, both from OpenCV Zoo):
  YuNet face detector (MIT) and SFace face recognizer (Apache 2.0).
If they are missing, the face check is skipped and everything else still works.
"""
from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from ..config import get_settings

log = logging.getLogger(__name__)

# Thresholds (tuned to be lenient: only clearly broken results are remade)
BLACK_MEAN = 14.0        # average brightness 0..255
BLANK_STD = 6.0          # almost one flat colour
BLUR_MIN = 12.0          # variance of the Laplacian on a 640 px wide grey copy
MOTION_MIN = 2.0         # average frame-to-frame change (0..255) in a 160x90 grey copy at 8 fps
FACE_MIN = 0.30          # SFace cosine similarity; same person is usually > 0.36 on photos


@dataclass
class Check:
    ok: bool = True
    problems: list[str] = field(default_factory=list)
    score: float = 1.0           # higher is better; used to keep the best of several tries
    details: dict = field(default_factory=dict)

    def fail(self, why: str, penalty: float = 1.0) -> None:
        self.ok = False
        self.problems.append(why)
        self.score -= penalty

    def as_meta(self) -> dict:
        return {"ok": self.ok, "problems": self.problems, "score": round(self.score, 3),
                **{k: round(v, 3) if isinstance(v, float) else v for k, v in self.details.items()}}


def _gray(img: Image.Image, width: int = 640) -> np.ndarray:
    g = img.convert("L")
    if g.width > width:
        g = g.resize((width, max(1, round(g.height * width / g.width))))
    return np.asarray(g, dtype=np.float32)


def _laplacian_var(a: np.ndarray) -> float:
    lap = (-4 * a[1:-1, 1:-1] + a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:])
    return float(lap.var())


# ---------------------------------------------------------------------------
# Faces
# ---------------------------------------------------------------------------
def _model_dir() -> Path:
    return Path(get_settings().face_model_dir)


@lru_cache(maxsize=1)
def _face_models():
    try:
        import cv2
    except ImportError:
        return None
    det = _model_dir() / "face_detection_yunet_2023mar.onnx"
    rec = _model_dir() / "face_recognition_sface_2021dec.onnx"
    if not det.exists() or not rec.exists():
        log.info("Face models not found in %s: face check skipped", _model_dir())
        return None
    try:
        return (cv2.FaceDetectorYN.create(str(det), "", (320, 320), 0.6),
                cv2.FaceRecognizerSF.create(str(rec), ""))
    except Exception as e:  # noqa: BLE001
        log.warning("Could not load face models: %s", e)
        return None


def face_models_ready() -> bool:
    return _face_models() is not None


def face_features(path: Path) -> list[np.ndarray]:
    """One feature vector per face found, biggest face first."""
    models = _face_models()
    if models is None:
        return []
    import cv2

    det, rec = models
    img = cv2.imread(str(path))
    if img is None:
        return []
    h, w = img.shape[:2]
    scale = min(1.0, 1280 / max(h, w))
    if scale < 1.0:
        img = cv2.resize(img, (round(w * scale), round(h * scale)))
        h, w = img.shape[:2]
    det.setInputSize((w, h))
    _, faces = det.detect(img)
    if faces is None:
        return []
    faces = sorted(faces, key=lambda f: -(f[2] * f[3]))
    return [rec.feature(rec.alignCrop(img, f)).flatten() for f in faces[:4]]


def face_similarity(path: Path, master: Path) -> float | None:
    """How much the main face in `path` looks like the face in `master` (None = no face to compare)."""
    models = _face_models()
    if models is None:
        return None
    a, b = face_features(path), face_features(master)
    if not a or not b:
        return None
    import cv2

    rec = models[1]
    return max(float(rec.match(f.reshape(1, -1), b[0].reshape(1, -1), cv2.FaceRecognizerSF_FR_COSINE)) for f in a)


# ---------------------------------------------------------------------------
# Pictures and clips
# ---------------------------------------------------------------------------
def check_image(path: Path, masters: list[Path] | None = None, hide_face: bool = False) -> Check:
    c = Check()
    with Image.open(path) as im:
        a = _gray(im)
    mean, std, sharp = float(a.mean()), float(a.std()), _laplacian_var(a)
    c.details.update(brightness=mean, contrast=std, sharpness=sharp)
    if mean < BLACK_MEAN:
        c.fail("black")
    elif std < BLANK_STD:
        c.fail("blank")
    elif sharp < BLUR_MIN:
        c.fail("blurry", 0.5)
    # Only a picture of one character can be compared fairly (with several, faces may be turned away)
    if c.ok and masters and len(masters) == 1:
        sim = face_similarity(path, masters[0])
        if sim is not None:
            c.details["face"] = sim
            c.score += sim
            if sim < FACE_MIN:
                c.fail("face does not match the character", 0.5)
    if c.ok and hide_face and face_features(path):
        c.fail("the face should stay hidden in shadow", 0.5)
    return c


def clip_frames(path: Path, fps: int = 8, size: tuple[int, int] = (160, 90)) -> np.ndarray:
    w, h = size
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={fps},scale={w}:{h},format=gray",
                        "-f", "rawvideo", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, h, w)


def check_clip(path: Path, masters: list[Path] | None = None) -> Check:
    c = Check()
    try:
        frames = clip_frames(path)
    except Exception as e:  # noqa: BLE001
        c.fail(f"unreadable clip ({e})")
        return c
    if len(frames) < 4:
        c.fail("too short")
        return c
    f = frames.astype(np.int16)
    motion = float(np.abs(np.diff(f, axis=0)).mean())
    mean = float(f.mean())
    c.details.update(motion=motion, brightness=mean)
    c.score += min(motion, 10.0) / 10.0
    if mean < BLACK_MEAN:
        c.fail("black")
    elif motion < MOTION_MIN:
        c.fail("almost no motion")
    # Faces drift during a clip: compare the middle and last frames with the character's master
    if c.ok and masters and len(masters) == 1 and face_models_ready():
        sims = []
        for at in ("50%", "last"):
            frame = path.with_suffix(f".{'mid' if at == '50%' else 'end'}.png")
            try:
                args = ["-sseof", "-0.2"] if at == "last" else ["-ss", f"{max(0.0, len(frames) / 16):.2f}"]
                subprocess.run(["ffmpeg", "-v", "error", "-y", *args, "-i", str(path), "-frames:v", "1", str(frame)],
                               check=True)
                s = face_similarity(frame, masters[0])
                if s is not None:
                    sims.append(s)
            except Exception:  # noqa: BLE001
                pass
            finally:
                frame.unlink(missing_ok=True)
        if sims:
            sim = sum(sims) / len(sims)
            c.details["face"] = sim
            c.score += sim
            if sim < FACE_MIN:
                c.fail("face changes during the clip", 0.5)
    return c

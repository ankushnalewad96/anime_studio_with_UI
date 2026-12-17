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
    return [rec.feature(rec.alignCrop(img, f)).flatten() for f in faces[:6]]


def face_boxes(path: Path) -> list[tuple[float, float, float, float]]:
    """(x, y, w, h) of every face found, in the picture's own pixels, biggest first."""
    models = _face_models()
    if models is None:
        return []
    import cv2

    det = models[0]
    img = cv2.imread(str(path))
    if img is None:
        return []
    h, w = img.shape[:2]
    scale = min(1.0, 1280 / max(h, w))
    if scale < 1.0:
        img = cv2.resize(img, (round(w * scale), round(h * scale)))
    det.setInputSize((img.shape[1], img.shape[0]))
    _, faces = det.detect(img)
    if faces is None:
        return []
    out = [(float(f[0]) / scale, float(f[1]) / scale, float(f[2]) / scale, float(f[3]) / scale) for f in faces]
    return sorted(out, key=lambda b: -(b[2] * b[3]))


# A real adult is about 7 to 8 heads tall, so the face box is about 1/10 of the body's height.
# Cartoon / chibi / toy figures have big heads (face 1/6 of the height or more).
BIG_HEAD = 0.13  # measured: realistic Yuto 0.10, toy-like 0.14, chibi 0.22


def face_to_body(face_h: float, body_h: float) -> float:
    return face_h / body_h if body_h > 0 else 0.0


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


def match_faces(sims: list[list[float]]) -> list[float | None]:
    """Pair each character with a different face in the picture, best pairs first.

    sims[m][f] is how much face f looks like character m's master. Returns, for each character,
    the similarity of the face given to them, or None when there were fewer faces than characters
    (that person is turned away or out of frame, which is allowed)."""
    pairs = sorted(((s, m, f) for m, row in enumerate(sims) for f, s in enumerate(row)), reverse=True)
    got: list[float | None] = [None] * len(sims)
    used: set[int] = set()
    for s, m, f in pairs:
        if got[m] is None and f not in used:
            got[m] = s
            used.add(f)
    return got


def faces_vs_masters(path: Path, masters: list[Path]) -> list[float | None] | None:
    """For each master picture, how much its own face in `path` looks like it (None = model missing)."""
    models = _face_models()
    if models is None:
        return None
    import cv2

    rec = models[1]
    faces = face_features(path)
    sims = []
    for m in masters:
        mf = face_features(m)
        if not mf:
            sims.append([-1.0] * len(faces))  # master without a detectable face: never blames anyone
            continue
        sims.append([float(rec.match(f.reshape(1, -1), mf[0].reshape(1, -1), cv2.FaceRecognizerSF_FR_COSINE))
                     for f in faces])
    got = match_faces(sims)
    return [None if g is None or g < -0.5 else g for g in got]


def _judge_faces(c: Check, sims: list[float | None], names: list[str] | None, what: str) -> None:
    """Fail the check when a visible face was given to a character but does not look like them."""
    seen = [s for s in sims if s is not None]
    if not seen:
        return
    c.details["face"] = min(seen)
    if len(sims) > 1:
        c.details["faces"] = [None if s is None else round(s, 3) for s in sims]
    c.score += sum(seen) / len(seen)
    bad = [i for i, s in enumerate(sims) if s is not None and s < FACE_MIN]
    if bad:
        who = ", ".join(names[i] if names and i < len(names) else f"person {i + 1}" for i in bad)
        c.fail(f"{what} ({who})" if len(sims) > 1 else what, 0.5)


# ---------------------------------------------------------------------------
# Pictures and clips
# ---------------------------------------------------------------------------
def check_image(path: Path, masters: list[Path] | None = None, hide_face: bool = False,
                names: list[str] | None = None) -> Check:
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
    # Every visible face is paired with one character (each face used once) and must look like them.
    # Someone turned away simply has no face to pair, which is fine.
    if c.ok and masters:
        sims = faces_vs_masters(path, masters)
        if sims is not None:
            _judge_faces(c, sims, names, "face does not match the character")
    if c.ok and hide_face and face_features(path):
        c.fail("the face should stay hidden in shadow", 0.5)
    return c


def clip_frames(path: Path, fps: int = 8, size: tuple[int, int] = (160, 90)) -> np.ndarray:
    w, h = size
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={fps},scale={w}:{h},format=gray",
                        "-f", "rawvideo", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, h, w)


def check_clip(path: Path, masters: list[Path] | None = None, names: list[str] | None = None) -> Check:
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
    # Faces drift during a clip: compare the middle and last frames with each character's master
    if c.ok and masters and face_models_ready():
        per: list[list[float]] = [[] for _ in masters]
        for at in ("50%", "last"):
            frame = path.with_suffix(f".{'mid' if at == '50%' else 'end'}.png")
            try:
                args = ["-sseof", "-0.2"] if at == "last" else ["-ss", f"{max(0.0, len(frames) / 16):.2f}"]
                subprocess.run(["ffmpeg", "-v", "error", "-y", *args, "-i", str(path), "-frames:v", "1", str(frame)],
                               check=True)
                for i, s in enumerate(faces_vs_masters(frame, masters) or []):
                    if s is not None:
                        per[i].append(s)
            except Exception:  # noqa: BLE001
                pass
            finally:
                frame.unlink(missing_ok=True)
        sims = [sum(x) / len(x) if x else None for x in per]
        _judge_faces(c, sims, names, "face changes during the clip")
    return c

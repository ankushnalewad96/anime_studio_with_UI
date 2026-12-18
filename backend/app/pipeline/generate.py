"""Picture and clip generation for shots and character masters."""
from __future__ import annotations

import logging
import random
import re
import subprocess
import tempfile
from pathlib import Path

from sqlalchemy.orm import Session

from .. import storage
from ..config import get_settings
from ..models import Asset, Character, Project, Shot
from ..runtime import runtime_value
from .backends import mock
from .looks import get_look, strip_pack_style
from .sheets import extra_negative, hidden_face, same_person_key, sheet_text, shot_details
from .quality import check_clip, check_image, face_features
from .backends.comfyui import ComfyClient
from .backends.workflows import (ACTION_NEGATIVE, STATIC_NEGATIVE, WAN_NEGATIVE, fill_custom, flux2_klein_graph, load_custom,
                                 UPSCALE_MODEL, qwen_edit_graph,
                                 wan22_14b_graph, wan22_5b_graph)

DEFAULT_VIDEO_STYLE = (
    "3D CGI animation, Chinese 3D donghua style, fluid expressive character animation, lively clearly visible "
    "motion, consistent character, cinematic lighting, smooth cinematic camera movement, sharp detailed frames"
)
# Added to every calm (non-fight) clip so the characters never freeze for 5 seconds
VIDEO_LIFE = (
    "Continuous clearly visible motion for the whole shot: the character breathes, blinks, shifts weight and "
    "moves head, shoulders and hands naturally with changing facial expression, hair and clothes move, "
    "light and particles drift, and the camera keeps moving smoothly"
)
CLOSEUP_MOTION = ("Soft emotional close-up: the eyes blink slowly and shimmer, a small change of expression, "
                  "the camera pushes in very slowly")
CLOSEUP_LIFE = (
    "Subtle cinematic donghua motion: individual hair strands and clothes sway gently in a soft breeze, natural "
    "breathing and slow blinking, light glints in the eyes, floating particles and petals drift through the light, "
    "very slow smooth push-in, the face stays perfectly consistent"
)
AUTO_MOTION = ("The people in the picture come alive: natural acting that fits the moment, small gestures and "
               "expression changes, the camera slowly pushes in")
# Words that tell Wan to freeze; swapped for small living movements
_STATIC_FIXES = [
    (r"\b(he|she|they) (?:does|do) not move\b", r"\1 stays in place, chest rising and falling, eyes and fingers twitching"),
    (r"\b(he|she|they) (?:does|do) not stand up\b", r"\1 stays seated, shifting slightly"),
    (r"\b(stands?|sits?) completely still\b", r"\1 almost still, chest heaving, hair and clothes moving"),
    (r"\bslow push-in\b", "steady push-in"),
    (r"\bslowly\b", "smoothly"),
    (r",?\s*stable camera\b", ""),
    (r",?\s*static camera\b", ""),
]


log = logging.getLogger(__name__)
from ..errors import UserFacingError  # noqa: E402  (re-exported for older imports)


def resolve_refs(db: Session, project: Project, refs: list[str]) -> list[Character]:
    chars = db.query(Character).filter(Character.project_id == project.id).all()
    found: list[Character] = []
    for r in refs:
        rl = r.strip().lower()
        match = next((c for c in chars if c.key.lower() == rl), None) or next(
            (c for c in chars if rl in [a.lower() for a in (c.aliases or [])] or c.name.lower() == rl), None
        )
        if not match:
            raise UserFacingError(f'No character called "{r}". Add it on the Characters page or fix the shot.')
        if match not in found:
            found.append(match)
    return found


def compose_image_prompt(project: Project, shot_prompt: str, details: str = "") -> str:
    p = shot_prompt.strip()
    look = get_look(project)
    if look:  # the series look replaces the pack's own style words
        p = strip_pack_style(p)
        return f"{p}. {details}. {look['image']}" if details else f"{p}, {look['image']}"
    if details:
        p = f"{p.rstrip(', .')}. {details}"
    style = (project.style_suffix or "").strip()
    if style and style[:40].lower() not in p.lower():
        p = f"{p.rstrip(', .')}, {style}"
    return p


def _liven(text: str) -> str:
    for pat, rep in _STATIC_FIXES:
        text = re.sub(pat, rep, text, flags=re.IGNORECASE)
    return text.strip().strip(",").strip()


# Camera directions a shot can ask for (the director pass picks one; you can change it per shot)
CAMERA_MOVES = {
    "static": "locked-off camera, the camera does not move, only the people and things in the picture move",
    "push_in": "the camera pushes in slowly and smoothly toward the subject",
    "pull_back": "the camera pulls back slowly, revealing more of the place",
    "pan_left": "the camera pans slowly to the left",
    "pan_right": "the camera pans slowly to the right",
    "orbit": "the camera slowly orbits around the subject in a smooth half circle",
    "tracking": "the camera tracks alongside the subject as they move, keeping them in frame",
    "handheld": "handheld camera with slight natural shake, close to the action",
    "crane_up": "the camera rises slowly upward like a crane shot",
    "tilt_up": "the camera tilts slowly upward",
    "dolly_zoom": "dramatic dolly zoom: the camera moves in while the background stretches away",
}


def auto_camera(prompt: str, action: bool = False) -> str:
    """A sensible camera move for a shot when none is chosen."""
    p = (prompt or "").lower()
    if action:
        return "handheld"
    if re.search(r"extreme close-?up|close-?up|portrait", p):
        return "push_in"
    if re.search(r"walk|run|stumbl|chase|follow", p):
        return "tracking"
    if re.search(r"wide|establishing|crowd|alone at the far end|small in the frame", p):
        return "pull_back" if re.search(r"alone|small|empty", p) else "pan_right"
    if re.search(r"shock|realis|freez|frozen|horror", p):
        return "dolly_zoom"
    return "push_in"


def compose_video_prompt(project: Project, motion: str, action: bool = False, closeup: bool = False,
                         camera: str = "") -> str:
    look = get_look(project)
    style = _liven(look["video"] if look else ((project.video_style or "").strip() or DEFAULT_VIDEO_STYLE))
    motion = _liven(motion).rstrip(".")
    motion = f"{motion}. {VIDEO_ACTION if action else (CLOSEUP_LIFE if closeup else VIDEO_LIFE)}"
    if camera in CAMERA_MOVES:
        motion = f"{motion}. Camera: {CAMERA_MOVES[camera]}"
    return f"{motion}. {style}"


# ---------------------------------------------------------------------------
# Fight / action shots
# ---------------------------------------------------------------------------
ACTION_WORDS = (
    "fight", "punch", "kick", "strike", "strikes", "slash", "sword", "blade", "clash", "dodge", "block",
    "attack", "battle", "combat", "uppercut", "elbow", "knee", "grapple", "throws him", "throws her",
    "parry", "lunge", "slam", "impact", "explosion", "blast", "martial", "sparring", "spar",
)
IMAGE_ACTION = (
    "dynamic mid-action pose, strong diagonal composition, dramatic foreshortening, motion blur on the fastest limb, "
    "dust and debris in the air, rim light, high contrast cinematic action frame, anatomically correct hands and limbs"
)
VIDEO_ACTION = (
    "High-speed martial arts choreography with powerful, fast strikes and clear impact, bodies move with weight "
    "and momentum and follow through, hair and clothes whip with the motion, dynamic camera follows the action, "
    "sharp clean motion, cinematic 3D donghua action, both characters keep the same face, hair and outfit"
)


def is_action(shot: Shot) -> bool:
    """A fight/action shot: set by hand, or found from words like punch, kick, sword."""
    if shot.action is not None:
        return bool(shot.action)
    text = f" {shot.prompt} {shot.motion_prompt} ".lower()
    return any(re.search(rf"\b{re.escape(w)}", text) for w in ACTION_WORDS)


def video_model(db: Session) -> str:
    v = str(runtime_value(db, "video_model") or "5b").strip().lower()
    return v if v in ("5b", "14b", "14b_smart", "14b_fast") else "5b"


def _master_paths(chars: list[Character], db: Session) -> list[Path]:
    return _masters_named(chars, db)[0]


def _masters_named(chars: list[Character], db: Session) -> tuple[list[Path], list[str]]:
    """Master pictures and the matching character names (characters without a picture are left out)."""
    paths, names = [], []
    for c in chars:
        if not c.master_asset_id:
            continue  # characters without a picture (e.g. a hidden-face stranger) use the text only
        a = db.get(Asset, c.master_asset_id)
        if a:
            paths.append(storage.abs_path(a.path))
            names.append(c.name)
    return paths, names


_PLACEHOLDER_CACHE: dict[tuple[str, float], bool] = {}


def looks_like_placeholder(path: Path) -> bool:
    try:
        key = (str(path), path.stat().st_mtime)
    except OSError:
        return False
    if key not in _PLACEHOLDER_CACHE:
        _PLACEHOLDER_CACHE[key] = _looks_like_placeholder(path)
    return _PLACEHOLDER_CACHE[key]


def _looks_like_placeholder(path: Path) -> bool:
    """True for a test-mode picture (a plain colour gradient with the prompt printed on it).

    Pictures made by this version record "backend" in their meta. Older ones don't, so we look at
    the pixels: test pictures have perfectly flat rows of colour near the top and bottom edges,
    and their blue channel is never dark.
    """
    try:
        from PIL import Image

        with Image.open(path) as im:
            im = im.convert("RGB")
            w, h = im.size
            if w < 64 or h < 64:
                return False
            rows = []
            for y in (4, h - 5):
                px = [im.getpixel((x, y)) for x in range(0, w, max(1, w // 64))]
                if len(set(px)) != 1:
                    return False
                rows.append(px[0])
            return rows[0] != rows[1] and rows[0][2] >= 60
    except Exception:
        return False


def is_placeholder(db: Session, asset_id: int | None) -> bool:
    if not asset_id:
        return False
    a = db.get(Asset, asset_id)
    if a is None:
        return False
    backend = (a.meta or {}).get("backend")
    if backend is not None:
        return backend == "mock"
    try:
        return looks_like_placeholder(storage.abs_path(a.path))
    except ValueError:
        return False


def has_placeholder_images(db: Session, shot: Shot) -> bool:
    sel = shot.selected_images or []
    return bool(sel) and any(is_placeholder(db, i) for i in sel)


def generate_image(db: Session, project: Project, prompt: str, ref_paths: list[Path], folder: str,
                   seed: int | None, label: str, on_tick=None, ref_labels: list[str] | None = None,
                   scene_ref: Path | None = None, characters: list[Character] | None = None,
                   avoid: str = "", best: bool = False, angle: str = "",
                   size: tuple[int, int] | None = None) -> str:
    """Make one picture and return its relative path.

    scene_ref: an earlier picture of the same shot. The new picture copies its place, light, people
    and outfits, so the two pictures of a shot look like the same moment from another camera."""
    s = get_settings()
    seed = seed if seed is not None else random.randint(1, 2**31)
    backend = runtime_value(db, "gen_backend")
    rel, out = storage.new_path(folder, ".png")
    if backend == "mock":
        mock.mock_image(prompt, ref_paths, *(size or image_size(db)), out, label=label, seed=seed)
        return rel
    width, height = size or image_size(db)
    if image_model(db).startswith("qwen") and is_low_vram(db) and \
            not str(runtime_value(db, "comfyui_video_urls") or "").strip():
        raise UserFacingError(
            "Qwen pictures need a 24 GB GPU. Put your RunPod address under 'GPU address for clips' on the "
            "Settings page (pictures then use it too), or choose the FLUX.2 klein picture model for your PC.")
    client = comfy_client(db, _server(db, "image"))
    if scene_ref is not None:
        ref_paths = [scene_ref, *ref_paths][:3]
        ref_labels = ["this same scene", *(ref_labels or [])][:3]
        prompt = ("Same scene, same moment, same place, lighting, people, faces, hair, glasses, outfits and art "
                  f"style as picture 1, seen from a different camera angle. {prompt}")
    names = [client.upload_image(p) for p in ref_paths]
    wf = s.image_workflow
    up = upscale_size(db, (width, height))
    if up and not wf.startswith("custom:") and \
            UPSCALE_MODEL not in client.model_files("UpscaleModelLoader", "model_name"):
        up = None  # the sharpening model isn't downloaded yet: plain size instead of failing
    if wf.startswith("custom:"):
        vals = {"{{PROMPT}}": prompt, "{{SEED}}": seed, "{{WIDTH}}": width, "{{HEIGHT}}": height,
                "{{STEPS}}": s.image_steps, "{{NEGATIVE}}": ""}
        for i in range(3):
            vals[f"{{{{IMAGE_{i + 1}}}}}"] = names[i] if i < len(names) else (names[0] if names else "")
        graph, out_node = fill_custom(load_custom(wf.split(":", 1)[1]), vals)
    elif image_model(db).startswith("qwen"):
        if names and ref_labels:
            who = ", ".join(f"picture {i + 1} is {n}" for i, n in enumerate(ref_labels[:3]))
            start = "" if scene_ref is not None else "New scene. "
            prompt = (f"{start}{who[0].upper()}{who[1:]}: keep each person's exact face, hair, glasses, marks and "
                      f"outfit from their picture. {prompt}")
        look = get_look(project)
        from .faces import ensure_angles, ensure_on_pod, ready, trigger_for

        if angle and on_tick is not None:
            before = getattr(on_tick, "step", "")
            _step(on_tick, "Putting the free camera-angle add-on on the pod (only once, a few minutes)")
            on_tick(0.0, "running")
            use_angles = ensure_angles(db, client)
            _step(on_tick, before)
        else:
            use_angles = bool(angle) and ensure_angles(db, client)
        if use_angles:  # the angles LoRA turns the camera around the person in picture 1
            prompt = f"<sks> {angle}. {prompt}"

        lora_chars, borrowed = [], set()
        for c in characters or []:  # a character without its own trained face may use its younger self's
            own = c if ready(c) else None
            sib = None if own else younger_self(db, c)
            if own:
                lora_chars.append((c, c))
            elif sib is not None and ready(sib):
                lora_chars.append((c, sib))
                borrowed.add(sib.lora_file)
        loras = ensure_on_pod(db, client, [src for _, src in lora_chars])
        loras = [(f, 0.6 if f in borrowed else w) for f, w in loras]  # lighter: same face, different age
        if loras:  # trained faces: name each one by its trigger word
            used = {f for f, _ in loras}
            tags = [f"{trigger_for(src)} is {c.name}" for c, src in lora_chars if src.lora_file in used]
            prompt = f"{'; '.join(tags)}. {prompt}"
        avoid = ", ".join(x for x in (avoid, extra_negative(characters or [])) if x)
        negative = ", ".join(x for x in ((look["negative"] if look else ""), avoid) if x)
        graph, out_node = qwen_edit_graph(prompt, names, width, height, s.qwen_steps, seed,
                                          fast=image_model(db) == "qwen_fast" and not best, upscale_to=up,
                                          negative=negative, loras=loras, angles=use_angles)
    else:
        # FLUX.2 klein has no "don't" list and drifts to flat 2D anime drawings, so the 3D look is said
        # first and plainly (the series look is 3D: Chinese 3D donghua, high-detail CG)
        prompt = f"{KLEIN_3D}. {re.sub(r'(?i)\b2d\b|\banime (?:drawing|illustration|art)\b', '3D', prompt)}"
        graph, out_node = flux2_klein_graph(prompt, names, width, height, s.image_steps, seed,
                                            low_vram=is_low_vram(db), upscale_to=up)
    files = client.run(graph, out_node, on_tick=on_tick, timeout_s=s.picture_timeout_s)
    out.write_bytes(files[0][1])
    return rel


KLEIN_3D = ("High-detail 3D CG render in the style of a premium Chinese 3D donghua, realistic 3D lighting, "
            "materials and soft shadows, volumetric 3D faces with natural skin texture; not a 2D drawing, no "
            "lineart, no cel shading, no flat colours")


def _step(on_tick, text: str) -> None:
    """Name the picture being made, so the Jobs panel shows e.g. "Side view (2 of 4)"."""
    if on_tick is not None:
        try:
            on_tick.step = text
        except AttributeError:
            pass


def generate_clip(db: Session, project: Project, prompt: str, image: Path, folder: str,
                  seed: int | None, on_tick=None, action: bool = False, end_image: Path | None = None) -> str:
    s = get_settings()
    seed = seed if seed is not None else random.randint(1, 2**31)
    backend = runtime_value(db, "gen_backend")
    rel, out = storage.new_path(folder, ".mp4")
    if backend == "mock":
        mock.mock_clip(image, out, s.video_frames / s.video_fps, s.video_fps, s.video_width, s.video_height)
        return rel
    client = comfy_client(db, _server(db, "video"))
    name = client.upload_image(image)
    model = video_model(db)
    wf = s.video_workflow
    if wf.startswith("custom:"):
        vals = {"{{PROMPT}}": prompt, "{{SEED}}": seed, "{{WIDTH}}": s.video_width, "{{HEIGHT}}": s.video_height,
                "{{FRAMES}}": s.video_frames, "{{FPS}}": s.video_fps, "{{STEPS}}": s.video_steps,
                "{{IMAGE_1}}": name, "{{NEGATIVE}}": ""}
        graph, out_node = fill_custom(load_custom(wf.split(":", 1)[1]), vals)
    elif model.startswith("14b"):
        # The 4-step Lightning LoRA calms motion down a lot, so it is never used on the high-noise
        # (motion) pass except in "fast". smart = full quality for fights, and for calm shots a
        # full-cfg motion pass followed by a quick Lightning finish (about 4x faster than full).
        mode = {"14b_fast": "fast", "14b_smart": "full" if action else "hybrid"}.get(model, "full")
        end_name = client.upload_image(end_image) if end_image else None
        negative = f"{WAN_NEGATIVE}，{ACTION_NEGATIVE if action else STATIC_NEGATIVE}"
        if get_look(project):
            negative += ", " + get_look(project)["video_negative"]
        w, h = (s.video14_hd_width, s.video14_hd_height) if clip_hd(db) else (s.video14_width, s.video14_height)
        graph, out_node = wan22_14b_graph(prompt, name, w, h, s.video14_frames,
                                          s.video14_fps, s.video14_steps, seed, negative=negative, mode=mode,
                                          end_image=end_name)
    else:
        graph, out_node = wan22_5b_graph(prompt, name, s.video_width, s.video_height, s.video_frames,
                                         s.video_fps, s.video_steps, seed)
    files = client.run(graph, out_node, on_tick=on_tick)
    data = files[0][1]
    if files[0][0].lower().endswith(".mp4"):
        out.write_bytes(data)
    else:  # e.g. webm/webp from a custom workflow: convert to mp4
        with tempfile.NamedTemporaryFile(suffix=Path(files[0][0]).suffix, delete=False) as tmp:
            tmp.write(data)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp.name, "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", str(out)], check=True)
    return rel


def _truthy(v) -> bool:
    return v is True or str(v).strip().lower() in ("1", "true", "yes", "on")


def clip_takes(db: Session) -> int:
    """How many versions of each clip to make; the quality check keeps the best one."""
    try:
        return max(1, min(3, int(runtime_value(db, "clip_takes") or 1)))
    except (TypeError, ValueError):
        return 1


def clip_hd(db: Session) -> bool:
    """Make 14B clips at 1280x720 instead of 832x480."""
    return _truthy(runtime_value(db, "clip_hd"))


def is_low_vram(db: Session) -> bool:
    return _truthy(runtime_value(db, "low_vram"))


def clip_mode(db: Session) -> str:
    return str(runtime_value(db, "clip_mode") or "ai").strip().lower()


def image_model(db: Session) -> str:
    """klein4b: FLUX.2 [klein] 4B (fits a 6 GB PC). qwen / qwen_fast: Qwen-Image-Edit 2511 (24 GB GPU,
    much better pictures and faces); it runs on the rented clip GPU when one is set."""
    v = str(runtime_value(db, "image_model") or "klein4b").strip().lower()
    return v if v in ("klein4b", "qwen", "qwen_fast") else "klein4b"


def upscale_size(db: Session, made: tuple[int, int] | None = None) -> tuple[int, int] | None:
    """Sharpen pictures to the final video size with Real-ESRGAN (needs its 64 MB model file).
    A picture made in another shape (upright model sheets, expressions) keeps its own shape: it is
    enlarged to the same long side instead of being cropped to 16:9 (which cut off heads and shoes)."""
    if not _truthy(runtime_value(db, "upscale")):
        return None
    s = get_settings()
    out = (s.out_width, s.out_height)
    if made:
        w, h = made
        if abs(w / h - out[0] / out[1]) > 0.02:
            k = max(out) / max(w, h)
            return int(w * k) // 8 * 8, int(h * k) // 8 * 8
    return out


def image_size(db: Session) -> tuple[int, int]:
    s = get_settings()
    if image_model(db).startswith("qwen"):
        return s.qwen_width, s.qwen_height
    w, h = s.image_width, s.image_height
    cap = 1536 * 864  # 6 GB cards manage this with the text encoder in normal RAM
    if is_low_vram(db) and w * h > cap:
        scale = (cap / (w * h)) ** 0.5
        w, h = int(w * scale) // 16 * 16, int(h * scale) // 16 * 16
    return w, h


def server_urls(db: Session, kind: str) -> list[str]:
    raw = ""
    if kind == "video" or (kind == "image" and image_model(db).startswith("qwen")):
        raw = str(runtime_value(db, "comfyui_video_urls") or "")
    if not raw.strip():
        raw = str(runtime_value(db, "comfyui_urls") or "")
    return [u.strip().rstrip("/") for u in raw.split(",") if u.strip()]


def server_password(db: Session, url: str) -> str:
    """Password for one ComfyUI address (RunPod's official template asks for one)."""
    url = url.rstrip("/")
    if url in server_urls(db, "video") and str(runtime_value(db, "comfyui_video_urls") or "").strip():
        return str(runtime_value(db, "comfyui_video_password") or "")
    return str(runtime_value(db, "comfyui_password") or "")


def comfy_client(db: Session, url: str):
    from .backends.comfyui import ComfyClient

    return ComfyClient(url, password=server_password(db, url))


def _server(db: Session, kind: str) -> str:
    from .backends.comfyui import pick_server

    urls = server_urls(db, kind)
    if len(urls) == 1:
        return urls[0]
    return pick_server(urls, {u: server_password(db, u) for u in urls})


# ---------------------------------------------------------------------------
# Shot level helpers used by the job runner
# ---------------------------------------------------------------------------
def _best_of(db: Session, make, check, seed: int, retries: int, takes: int = 1) -> tuple[str, int, dict]:
    """Make `takes` versions (more if the check fails, up to takes + retries) and keep the best.
    Returns the best try: (relative path, seed, quality info for the asset's meta)."""
    if not _truthy(runtime_value(db, "auto_check")) or runtime_value(db, "gen_backend") == "mock":
        return make(seed), seed, {}
    best = None
    takes = max(1, takes)
    for attempt in range(takes + retries):
        sd = seed + attempt * 7919
        rel = make(sd)
        try:
            qc = check(storage.abs_path(rel))
        except Exception as e:  # noqa: BLE001  (a broken check never blocks the episode)
            log.warning("Quality check failed to run: %s", e)
            return rel, sd, {}
        info = {**qc.as_meta(), "tries": attempt + 1}
        if best is None or qc.score > best[2]["score"]:
            best = (rel, sd, info)
        if attempt + 1 >= takes and best[2]["ok"]:
            break
        log.info("Try %d failed the check (%s), making it again", attempt + 1, ", ".join(qc.problems))
    best[2]["tries"] = attempt + 1
    return best


def shot_images(db: Session, shot: Shot, count: int = 2, seed: int | None = None, on_tick=None) -> list[int]:
    ep = shot.episode
    project = ep.project
    if shot.reuse_of:
        raise UserFacingError(f"Shot {shot.number} reuses shot {shot.reuse_of}'s pictures, so nothing to make.")
    if not shot.prompt.strip():
        raise UserFacingError(f"Shot {shot.number} has no prompt yet.")
    chars = resolve_refs(db, project, shot.refs or [])
    missing = [c.name for c in chars if not c.master_asset_id and c.key != "STRANGER"]
    if missing:
        raise UserFacingError(
            f"Shot {shot.number} needs a master picture for: {', '.join(missing)}. "
            "Upload or generate it on the Characters page first."
        )
    refs = _master_paths(chars, db)
    shown = [c for c in chars if not hidden_face(c.sheet)]
    masters_only, shown_names = _masters_named(shown, db)
    hide = bool(chars) and not shown  # only hidden-face characters: no face may show
    ref_labels = [c.name for c in chars if c.master_asset_id and db.get(Asset, c.master_asset_id)]
    if len(chars) == 1 and chars[0].expressions_asset_id and len(refs) == 1:
        # One character: also show the model their expression sheet (same face in every emotion)
        ex = db.get(Asset, chars[0].expressions_asset_id)
        if ex and (ex.meta or {}).get("from_master") == chars[0].master_asset_id:
            refs.append(storage.abs_path(ex.path))
            ref_labels.append(f"{chars[0].name}'s expression sheet")
    from .locations import location_of

    loc = location_of(db, shot)  # the place's fixed look, and its empty plate picture for wider shots
    plate = db.get(Asset, loc.plate_asset_id) if loc and loc.plate_asset_id else None
    if plate and len(refs) < 3 and not re.search(r"close-?up|portrait", shot.prompt or "", re.I):
        refs.append(storage.abs_path(plate.path))
        ref_labels.append(f"the place, {loc.name} (use its layout, furniture, colours and light)")
    action = is_action(shot)
    extra = f", {IMAGE_ACTION}" if action else ""
    details = shot_details(chars)  # every character's locked face and body, in every picture
    if loc:
        details = ", ".join(x for x in (details, f"Location, always the same: {loc.name}, {loc.description}") if x)
    # The pack's own style words are removed first, so the fight words added after them are kept
    prompt = compose_image_prompt(project, strip_pack_style(shot.prompt.strip()).rstrip(", .") + extra, details)
    end_prompt = (compose_image_prompt(project, strip_pack_style(shot.end_prompt.strip()).rstrip(", .") + extra,
                                       details)
                  if (shot.end_prompt or "").strip() else "")
    ids = []
    base_seed = seed if seed is not None else random.randint(1, 2**30)
    first: Path | None = None
    for i in range(count):
        # With an end pose, A is how the move starts and B is how it ends (same seed keeps them alike).
        # Every later picture is built from picture A, so a shot never cuts to different-looking people.
        if end_prompt:
            p, sd, label = (prompt if i % 2 == 0 else end_prompt), base_seed + (i // 2) * 1000, \
                ("start" if i % 2 == 0 else "end")
        else:
            p, sd, label = prompt, base_seed + i * 1000, "ABCDEFGH"[i % 8]
        rel, sd, qc = _best_of(
            db, lambda seed_: generate_image(db, project, p, refs, f"projects/{project.id}/ep{ep.number}/shots",
                                             seed_, f"Shot {shot.number} · {label}", on_tick, ref_labels=ref_labels,
                                             scene_ref=first if i > 0 else None, characters=chars),
            lambda path: check_image(path, masters_only, hide_face=hide, names=shown_names), sd, get_settings().picture_retries)
        if i == 0:
            first = storage.abs_path(rel)
        a = Asset(project_id=project.id, kind="image", path=rel, shot_id=shot.id,
                  meta={"seed": sd, "prompt": p, "refs": [c.key for c in chars],
                        "backend": runtime_value(db, "gen_backend"),
                        **({"quality": qc} if qc else {}),
                        **({"pose": label} if end_prompt else {})})
        db.add(a)
        db.flush()
        ids.append(a.id)
    # Show the new pictures when nothing is picked yet, or when the picked ones are only
    # test-mode placeholders and these are real ones.
    if not shot.selected_images or (runtime_value(db, "gen_backend") != "mock" and has_placeholder_images(db, shot)):
        shot.selected_images = ids[:2]
    db.commit()
    return ids


def shot_clip(db: Session, shot: Shot, seed: int | None = None, on_tick=None) -> int:
    if clip_mode(db) == "zoom":
        raise UserFacingError(
            "Clips are set to the zoom/pan effect (no GPU), which is added when the video is edited. "
            "To make AI clips, choose 'AI clips' on the Settings page."
        )
    ep = shot.episode
    project = ep.project
    src_shot = shot
    if shot.reuse_of:
        src_shot = next((s for s in ep.shots if s.number == shot.reuse_of), shot)
    if not src_shot.selected_images:
        raise UserFacingError(f"Shot {shot.number} has no picture yet. Make the pictures first.")
    img = db.get(Asset, src_shot.selected_images[0])
    action = is_action(shot)
    closeup = not action and bool(re.search(r"close-?up|portrait|head and shoulders", src_shot.prompt or "", re.I))
    # "Still" shots get gentle living motion; close-ups get the soft donghua style (open models do this well)
    motion = shot.motion_prompt.strip() or (CLOSEUP_MOTION if closeup else AUTO_MOTION)
    try:  # every character whose face shows is checked for drift, each against their own master
        masters, names = _masters_named([c for c in resolve_refs(db, project, src_shot.refs or [])
                                         if not hidden_face(c.sheet)], db)
    except Exception:  # noqa: BLE001
        masters, names = [], []
    end_img = None
    if (src_shot.end_prompt or "").strip() and len(src_shot.selected_images) > 1:
        if video_model(db).startswith("14b"):
            end_img = db.get(Asset, src_shot.selected_images[1])
    camera = shot.camera or src_shot.camera or auto_camera(src_shot.prompt, action)
    prompt = compose_video_prompt(project, motion, action, closeup, camera)
    seed = seed if seed is not None else random.randint(1, 2**30)
    rel, seed, qc = _best_of(
        db, lambda seed_: generate_clip(db, project, prompt, storage.abs_path(img.path),
                                        f"projects/{project.id}/ep{ep.number}/clips", seed_, on_tick, action=action,
                                        end_image=storage.abs_path(end_img.path) if end_img else None),
        lambda path: check_clip(path, masters, names), seed, get_settings().clip_retries, takes=clip_takes(db))
    parts = 1
    if not end_img and _truthy(runtime_value(db, "extend_clips")):
        need = shot_seconds(shot)
        have = _clip_seconds(storage.abs_path(rel))
        if have and need > have + 1.0:  # a long shot: continue the motion from the last frame instead of freezing
            if on_tick is not None:
                on_tick.step = "Second part of the clip (continues the motion)"
            rel = extend_clip(db, project, prompt, rel, f"projects/{project.id}/ep{ep.number}/clips", seed + 1,
                              on_tick, action)
            parts = 2
    a = Asset(project_id=project.id, kind="video", path=rel, shot_id=shot.id,
              meta={"prompt": prompt, "from_image": img.id, "action": action, "model": video_model(db), "seed": seed,
                    "camera": camera, "parts": parts,
                    **({"quality": qc} if qc else {}),
                    **({"to_image": end_img.id} if end_img else {})})
    db.add(a)
    db.flush()
    shot.video_asset_id = a.id
    db.commit()
    return a.id


def shot_seconds(shot: Shot) -> float:
    """About how long a shot plays in the edit: its voice lines (real length, or guessed from the words)."""
    from .assemble import GAP, LEAD, TAIL

    lines = [ln for ln in shot.episode.lines if ln.shot_number == shot.number and ln.kind == "voice"]
    if not lines:
        return max(shot.min_duration or 0.0, 2.5)
    talk = sum(ln.duration if ln.duration > 0 else len(ln.text.split()) / 2.5 + 0.3 for ln in lines)
    return max(shot.min_duration or 0.0, LEAD + talk + GAP * (len(lines) - 1) + TAIL)


def _clip_seconds(path: Path) -> float:
    try:
        from .assemble import media_duration

        return media_duration(path)
    except Exception:  # noqa: BLE001
        return 0.0


def extend_clip(db: Session, project: Project, prompt: str, rel: str, folder: str, seed: int, on_tick=None,
                action: bool = False) -> str:
    """Make a second clip that starts from the last frame of the first, and join them (about 10 s of motion)."""
    first = storage.abs_path(rel)
    with tempfile.TemporaryDirectory() as tmp:
        last = Path(tmp) / "last.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-sseof", "-0.1", "-i", str(first), "-frames:v", "1",
                        "-update", "1", str(last)], check=True)
        second = storage.abs_path(generate_clip(db, project, prompt + ". The motion continues smoothly from the "
                                                "first frame", last, folder, seed, on_tick, action=action))
        out_rel, out = storage.new_path(folder, ".mp4")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(first), "-i", str(second), "-filter_complex",
                        "[1:v]trim=start_frame=1,setpts=PTS-STARTPTS[b];[0:v][b]concat=n=2:v=1:a=0[v]",
                        "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
                        str(out)], check=True)
    return out_rel


def talking_line(db: Session, shot: Shot):
    """The voice line spoken on screen in this shot: said by a character who is in the shot, and not
    the narrator (the series' most frequent speaker, whose lines are voice-over). None if there is none."""
    from collections import Counter

    from ..models import Line

    ep = shot.episode
    counts = Counter(ln.speaker for ln in ep.lines if ln.kind == "voice" and ln.speaker)
    narrator = counts.most_common(1)[0][0] if counts else ""
    try:
        chars = resolve_refs(db, ep.project, shot.refs or [])
    except Exception:  # noqa: BLE001
        return None
    names = set()
    for c in chars:
        if hidden_face(c.sheet):
            continue
        names |= {c.name.lower(), c.name.split()[0].lower(), *(a.lower() for a in (c.aliases or []))}
    for ln in sorted((ln for ln in ep.lines if ln.shot_number == shot.number), key=lambda x: x.order):
        if ln.kind == "voice" and ln.speaker and ln.speaker != narrator and ln.speaker.lower() in names:
            return ln
    return None


def _line_offset(shot: Shot, line) -> float:
    """When the line starts inside its shot in the edited video (same rule as the editor)."""
    from .assemble import GAP, LEAD

    t = LEAD
    for ln in sorted((x for x in shot.episode.lines if x.shot_number == shot.number), key=lambda x: x.order):
        if ln.kind != "voice" or not ln.audio_asset_id or ln.duration <= 0:
            continue
        if ln.id == line.id:
            return t
        t += ln.duration + GAP
    return t


def shot_lipsync(db: Session, shot: Shot, seed: int | None = None, on_tick=None) -> int:
    """Remake a talking shot's clip so the mouth moves with the voice line (Wan 2.2 S2V)."""
    from .backends.workflows import WAN_S2V_FILES, wan22_s2v_graph
    from .sound import ensure_models

    line = talking_line(db, shot)
    if line is None:
        raise UserFacingError(f"Nobody in shot {shot.number} speaks on screen, so there is nothing to lip sync.")
    if not line.audio_asset_id:
        raise UserFacingError(f"Make the voices first: shot {shot.number}'s line has no voice yet.")
    src = shot
    if shot.reuse_of:
        src = next((s for s in shot.episode.shots if s.number == shot.reuse_of), shot)
    if not src.selected_images:
        raise UserFacingError(f"Shot {shot.number} has no picture yet. Make the pictures first.")
    project = shot.episode.project
    img = db.get(Asset, src.selected_images[0])
    voice = storage.abs_path(db.get(Asset, line.audio_asset_id).path)
    s = get_settings()
    folder = f"projects/{project.id}/ep{shot.episode.number}/clips"
    seed = seed if seed is not None else random.randint(1, 2**30)
    offset = _line_offset(shot, line)
    frames = int((offset + line.duration + 0.3) * 16) + 1
    backend = runtime_value(db, "gen_backend")
    if backend == "mock":
        rel, out = storage.new_path(folder, ".mp4")
        mock.mock_clip(storage.abs_path(img.path), out, min(4.8, frames / 16), 16, s.video_width, s.video_height)
    else:
        client = comfy_client(db, _server(db, "video"))
        ensure_models(db, client, WAN_S2V_FILES, "lip sync", on_tick)
        with tempfile.TemporaryDirectory() as tmp:  # the voice, starting exactly when it starts in the video
            wav = Path(tmp) / f"line{line.id}.wav"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voice), "-af",
                            f"adelay={int(offset * 1000)}:all=1,apad=pad_dur=0.5", "-ar", "16000", "-ac", "1",
                            str(wav)], check=True)
            audio_name = client.upload_image(wav, "audio/wav")
        name = client.upload_image(storage.abs_path(img.path))
        speaker = line.speaker
        prompt = compose_video_prompt(project, f"{speaker} is talking, clearly speaking the words with natural lip "
                                               "movement and small natural head and eye movement, same face", False, True)
        w, h = s.video14_width, s.video14_height
        if on_tick:
            on_tick.step = f"Lip sync for shot {shot.number}"
        graph, node = wan22_s2v_graph(prompt, name, audio_name, w, h, frames, seed)
        rel, out = storage.new_path(folder, ".mp4")
        out.write_bytes(client.run(graph, node, on_tick=on_tick)[0][1])
    a = Asset(project_id=project.id, kind="video", path=rel, shot_id=shot.id,
              meta={"lipsync": True, "line_id": line.id, "from_image": img.id, "seed": seed, "model": "wan22_s2v",
                    "backend": backend})
    db.add(a)
    db.flush()
    shot.video_asset_id = a.id
    db.commit()
    return a.id


EXPRESSIONS = ("neutral", "happy smiling", "laughing", "sad with teary eyes", "angry", "surprised",
               "embarrassed and blushing", "determined")


def character_expressions(db: Session, character: Character, seed: int | None = None, on_tick=None) -> int:
    """An expression sheet like a studio's: the same face in eight expressions, built from the master.
    Each expression is its own picture made from the master (and face-checked against it), then the
    eight are tiled into a clean labelled grid. Used as an extra reference for shots with this
    character alone, so emotions never change the face."""
    project = character.project
    master = db.get(Asset, character.master_asset_id) if character.master_asset_id else None
    if master is None:
        raise UserFacingError(f"{character.name} has no master picture yet.")
    master_path = storage.abs_path(master.path)
    sheet = sheet_text(character.name, character.sheet)
    avoid = extra_negative([character])
    hidden = hidden_face(character.sheet)
    seed = seed if seed is not None else random.randint(1, 2**30)
    cells, metas = [], []
    for i, expr in enumerate(EXPRESSIONS):
        _step(on_tick, f"{expr.split(' with ')[0].split(' and ')[0].capitalize()} ({i + 1} of {len(EXPRESSIONS)})")
        prompt = compose_image_prompt(
            project,
            f"Head-and-shoulders portrait of the exact same single person as picture 1, {expr} expression. "
            "Same face, age, hair, glasses, skin marks and the same outfit as picture 1, nothing added or "
            "removed. Only this one person, centred, facing the camera, plain light grey background, even "
            "studio lighting, no text",
            f"Exact character details: {sheet}" if sheet else "",
        )
        rel, sd, qc = _best_of(db, lambda sd, p=prompt, e=expr: generate_image(
                                   db, project, p, [master_path], f"projects/{project.id}/characters/cells", sd,
                                   f"{character.name} {e}", on_tick, ref_labels=[character.name], avoid=avoid,
                                   best=True, size=EXPR_SIZE),
                               lambda path: check_image(path, None if hidden else [master_path], hide_face=hidden),
                               seed + i * 101, 1)
        cells.append((expr, storage.abs_path(rel)))
        metas.append({"expression": expr, "path": rel, "seed": sd, **({"quality": qc} if qc else {})})
    rel, out = storage.new_path(f"projects/{project.id}/characters", ".png")
    tile_grid(cells, out)
    a = Asset(project_id=project.id, kind="expressions", path=rel,
              meta={"character_id": character.id, "from_master": master.id, "sheet_v": SHEET_VERSION, "seed": seed, "cells": metas,
                    "backend": runtime_value(db, "gen_backend")})
    db.add(a)
    db.flush()
    character.expressions_asset_id = a.id
    db.commit()
    return a.id


def subject_box(path_or_im) -> tuple[int, int, int, int] | None:
    """Box around the person on a plain studio background (pixels that differ from the corners)."""
    import numpy as np
    from PIL import Image

    im = path_or_im if isinstance(path_or_im, Image.Image) else Image.open(path_or_im)
    small = im.convert("RGB").resize((160, int(160 * im.height / im.width)))
    a = np.asarray(small).astype(np.int16)
    h, w = a.shape[:2]
    k = max(2, w // 20)
    bg = np.median(np.concatenate([a[:k, :k].reshape(-1, 3), a[:k, -k:].reshape(-1, 3)]), axis=0)
    diff = np.abs(a - bg).max(axis=2) > 28
    cols, rows = np.where(diff.mean(axis=0) > 0.02)[0], np.where(diff.mean(axis=1) > 0.02)[0]
    if len(cols) == 0 or len(rows) == 0:
        return None
    sx, sy = im.width / w, im.height / h
    return int(cols[0] * sx), int(rows[0] * sy), int((cols[-1] + 1) * sx), int((rows[-1] + 1) * sy)


def _framed(qc, path: Path, full_body: bool = True):
    """Fail a sheet picture whose person is cut off at the sides or too small (and so badly framed)."""
    if not qc.ok:
        return qc
    try:
        from PIL import Image

        with Image.open(path) as im:
            w, h = im.size
            box = subject_box(im)
    except Exception:  # noqa: BLE001
        return qc
    if box is None:
        qc.fail("no person found", 0.8)
        return qc
    x0, y0, x1, y1 = box
    m = w * 0.015
    mh = h * 0.015
    try:  # a big face means the camera is close: a portrait, not the whole body
        from .quality import face_boxes

        faces = face_boxes(path) if full_body else []
    except Exception:  # noqa: BLE001
        faces = []
    if faces and faces[0][3] > 0.13 * h:  # whole body: the face is under a tenth of the picture's height
        qc.fail("close-up instead of the whole body (face too big)", 0.8)
    elif full_body and y0 <= mh and y1 >= h - mh:  # fills the picture top to bottom: a close-up, not the whole body
        qc.fail("close-up instead of the whole body (head or shoes cut off)", 0.8)
    elif x0 <= m and x1 >= w - m:
        qc.fail("person cut off at both sides", 0.6)
    elif full_body and (y1 - y0) < 0.55 * h:
        qc.fail("person too small or not whole", 0.6)
    elif abs((x0 + x1) / 2 - w / 2) > 0.25 * w:
        qc.fail("person not centred", 0.4)
    return qc


def tile_grid(cells: list[tuple[str, Path | None]], out: Path, cols: int = 4, cw: int = 384, ch: int = 480) -> None:
    """Crop each picture to a centred portrait and lay them out in rows with a label under each.
    A cell with no picture (not uploaded yet) is left as an empty grey box."""
    from PIL import Image, ImageDraw, ImageFont

    label_h, gap = 40, 8
    rows = (len(cells) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cw + (cols + 1) * gap, rows * (ch + label_h) + (rows + 1) * gap),
                      (214, 216, 220))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default(size=22)
    except TypeError:  # older Pillow
        font = ImageFont.load_default()
    for n, (label, path) in enumerate(cells):
        if path is None or not Path(path).exists():
            r, c = divmod(n, cols)
            x, y = gap + c * (cw + gap), gap + r * (ch + label_h + gap)
            draw.rectangle((x, y, x + cw, y + ch), fill=(236, 237, 240))
            text = label.split(" with ")[0].split(" and ")[0].capitalize() + " (missing)"
            draw.text((x + (cw - draw.textlength(text, font=font)) / 2, y + ch + 8), text, fill=(120, 122, 126), font=font)
            continue
        with Image.open(path) as im:
            im = im.convert("RGB")
            w, h = im.size
            tw = min(w, int(h * cw / ch))  # a portrait slice from the middle of a wide picture
            th = min(h, int(tw * ch / cw))
            box = subject_box(im)
            cx = (box[0] + box[2]) // 2 if box else w // 2  # keep the person in the middle of the cell
            left = min(max(0, cx - tw // 2), w - tw)
            top = max(0, int((h - th) * (0.2 if ch < 600 else 0.5)))
            im = im.crop((left, top, left + tw, top + th)).resize((cw, ch), Image.LANCZOS)
        r, c = divmod(n, cols)
        x, y = gap + c * (cw + gap), gap + r * (ch + label_h + gap)
        sheet.paste(im, (x, y))
        text = label.split(" with ")[0].split(" and ")[0].capitalize()
        tw_ = draw.textlength(text, font=font)
        draw.text((x + (cw - tw_) / 2, y + ch + 8), text, fill=(40, 42, 46), font=font)
    sheet.save(out)


SHEET_VERSION = 2  # sheets made before the upright-crop fix (cut-off heads) are made again by the one-click button

# Sheet pictures are made upright (about 1 megapixel), so a whole standing person fills the frame
TURN_SIZE, EXPR_SIZE = (768, 1344), (896, 1120)
TURN_ANGLES = {"Front": "front view eye-level shot wide shot", "Side": "left side view eye-level shot wide shot",
               "Back": "back view eye-level shot wide shot", "Face": ""}
TURN_VIEWS = (
    ("Front", "full-length full-body front view, standing straight facing the camera, arms relaxed at the sides, whole "
              "figure from head to shoes visible"),
    ("Side", "full-body side profile view, the body turned 90 degrees to the left so only the left side and the "
             "profile of the head are seen, whole figure from head to shoes visible"),
    ("Back", "full-body back view, the person turned away from the camera so only the back of the head, the "
             "back and the heels are seen, face not visible, whole figure from head to shoes visible"),
    ("Face", "head-and-shoulders portrait, front view, the whole head with hair and both ears and the "
             "shoulders in the picture, centred"),
)


def character_turnaround(db: Session, character: Character, seed: int | None = None, on_tick=None) -> int:
    """A studio turnaround: front, side and back views plus a face close-up of the same person, each made
    as its own picture from the master (one person per picture, so the views really differ), then laid
    side by side with labels. For checking every detail before approving, and for the face training."""
    project = character.project
    master = db.get(Asset, character.master_asset_id) if character.master_asset_id else None
    if master is None:
        raise UserFacingError(f"{character.name} has no master picture yet.")
    master_path = storage.abs_path(master.path)
    sheet = sheet_text(character.name, character.sheet)
    avoid = extra_negative([character])
    hidden = hidden_face(character.sheet)
    seed = seed if seed is not None else random.randint(1, 2**30)
    cells, metas = [], []
    for i, (label, view) in enumerate(TURN_VIEWS):
        _step(on_tick, f"{label} view ({i + 1} of {len(TURN_VIEWS)})")
        if hidden and label == "Face":  # the head must still be in the picture, only the face is dark
            view = ("head-and-shoulders portrait from the top of the head down to the upper chest, the whole head "
                    "and hair or hat fill the upper half of the picture, the face hidden in deep shadow under the "
                    "hat brim or hair, only the chin and a thin smile lit")
        elif label != "Face":
            view += (", the camera far enough away that the whole person fits with empty background above the "
                     "head and below the shoes")
        prompt = compose_image_prompt(
            project,
            f"Character reference picture of the exact same single person as picture 1: {view}. Same face, "
            "hair, body, outfit and accessories as picture 1. Only this one person, plain light grey studio "
            "background, even studio lighting, no text",
            f"Exact character details: {sheet}" if sheet else "",
        )
        face_view = label in ("Front", "Face") and not hidden
        rel, sd, qc = _best_of(db, lambda sd, p=prompt, lb=label: generate_image(
                                   db, project, p, [master_path], f"projects/{project.id}/characters/cells", sd,
                                   f"{character.name} {lb.lower()} view", on_tick, ref_labels=[character.name],
                                   avoid=avoid + (", face, eyes, looking at the camera" if lb == "Back" else ""), best=True,
                                   angle=TURN_ANGLES[lb], size=TURN_SIZE),
                               lambda path, f=face_view, lb=label: _framed(check_image(
                                   path, [master_path] if f else None, hide_face=hidden and lb != "Back"),
                                   path, full_body=lb != "Face"),
                               seed + i * 101, 1 if label == "Face" and not hidden else 2)
        cells.append((label, storage.abs_path(rel)))
        metas.append({"view": label, "path": rel, "seed": sd, **({"quality": qc} if qc else {})})
    rel, out = storage.new_path(f"projects/{project.id}/characters", ".png")
    tile_grid(cells, out, cols=4, cw=384, ch=672)
    a = Asset(project_id=project.id, kind="turnaround", path=rel,
              meta={"character_id": character.id, "from_master": master.id, "sheet_v": SHEET_VERSION, "seed": seed, "cells": metas,
                    "backend": runtime_value(db, "gen_backend")})
    db.add(a)
    db.flush()
    character.turnaround_asset_id = a.id
    db.commit()
    return a.id


SHEET_SLOTS = {"turnaround": [v[0] for v in TURN_VIEWS], "expressions": list(EXPRESSIONS)}


def put_sheet_picture(db: Session, character: Character, kind: str, slot: str, rel: str) -> int:
    """Puts your own picture (for example one made in another app) into one box of the front/side/back
    sheet or the expression sheet. The other boxes keep their pictures; the sheet is laid out again."""
    if kind not in SHEET_SLOTS:
        raise UserFacingError("Choose the views sheet or the expressions sheet.")
    slots = SHEET_SLOTS[kind]
    match = [s for s in slots if s.lower() == slot.strip().lower()]
    if not match:
        raise UserFacingError(f"Unknown box '{slot}'. Choose one of: {', '.join(slots)}.")
    slot = match[0]
    master = db.get(Asset, character.master_asset_id) if character.master_asset_id else None
    if master is None:
        raise UserFacingError(f"Upload or make {character.name}'s main face picture first.")
    key = "view" if kind == "turnaround" else "expression"
    old_id = character.turnaround_asset_id if kind == "turnaround" else character.expressions_asset_id
    old = db.get(Asset, old_id) if old_id else None
    by_slot: dict[str, dict] = {}
    if old and (old.meta or {}).get("from_master") == master.id and (old.meta or {}).get("sheet_v", 1) >= SHEET_VERSION:
        for m in (old.meta or {}).get("cells", []):
            if m.get(key) in slots and m.get("path"):
                by_slot[m[key]] = m
    by_slot[slot] = {key: slot, "path": rel, "uploaded": True}
    metas = [by_slot[s] for s in slots if s in by_slot]
    cells = [(s, storage.abs_path(by_slot[s]["path"]) if s in by_slot else None) for s in slots]
    out_rel, out = storage.new_path(f"projects/{character.project_id}/characters", ".png")
    if kind == "turnaround":
        tile_grid(cells, out, cols=4, cw=384, ch=672)
    else:
        tile_grid(cells, out)
    a = Asset(project_id=character.project_id, kind=kind, path=out_rel,
              meta={"character_id": character.id, "from_master": master.id, "sheet_v": SHEET_VERSION,
                    "cells": metas, "backend": "upload", "uploaded": True})
    db.add(a)
    db.flush()
    if kind == "turnaround":
        character.turnaround_asset_id = a.id
    else:
        character.expressions_asset_id = a.id
    db.commit()
    return a.id


def approved_face(db: Session, character: Character) -> Asset | None:
    """The newest face of this character that you approved (made again later, it keeps this face)."""
    rows = (db.query(Asset).filter(Asset.project_id == character.project_id, Asset.kind == "master")
            .order_by(Asset.id.desc()).all())
    for a in rows:
        m = a.meta or {}
        if m.get("character_id") == character.id and m.get("approved") and not is_placeholder(db, a.id) \
                and not is_toy_picture(a):
            return a
    if character.approved and character.master_asset_id and not is_placeholder(db, character.master_asset_id):
        cur = db.get(Asset, character.master_asset_id)
        return None if is_toy_picture(cur) else cur
    return None


def character_master(db: Session, character: Character, seed: int | None = None, on_tick=None,
                     new_face: bool = False) -> int:
    project = character.project
    desc = re.sub(r"^Use (this|these) exact[^.]*[.]\s*", "", character.description.strip())
    sheet = sheet_text(character.name, character.sheet)
    if sheet:  # the locked sheet decides every detail; the pack's older one-line description could contradict it
        desc = character.name
    own = None if new_face else approved_face(db, character)
    base = None if own else younger_self(db, character)  # e.g. Yuto at 30 is made from Yuto at 18's face
    base_path = storage.abs_path(db.get(Asset, base.master_asset_id).path) if base else None
    if own:  # keep the approved face: picture 1 is that face, only quality, look and details are redone
        base_path = storage.abs_path(own.path)
        desc = ("The exact same person as picture 1, same identity: keep his or her exact face shape, eyes, eye "
                "colour, brows, nose, ears, lips, skin tone, skin marks, hair colour, hairstyle, hairline and "
                f"glasses from picture 1; redraw in the style described with realistic adult human proportions "
                "(about 7.5 heads tall, natural-sized head and eyes), never cartoon or chibi proportions. "
                f"{character.name}")
    elif base:
        desc = (f"The exact same person as picture 1, now {_age_gap(base, character)}: keep his or her exact face "
                "shape, eyes, eye colour, brows, nose, ears, lips, skin marks, hair colour, hairline and glasses "
                f"from picture 1, only the age, build, grooming and clothes change as described. {character.name}")
    prompt = compose_image_prompt(
        project,
        f"{desc}, "
        "full body character reference picture, standing, front view, relaxed natural pose, arms slightly away "
        "from the body, whole figure from head to shoes visible, plain light grey studio background",
        (f"Exact character details: {sheet}. Highly detailed face, eyes, nose, ears, hair strands, hands with "
         "five fingers, fabric texture") if sheet else "",
    )
    seed = seed if seed is not None else random.randint(1, 2**30)
    real = runtime_value(db, "gen_backend") != "mock"
    hidden = hidden_face(character.sheet)
    takes = max(1, min(4, int(runtime_value(db, "face_takes") or 1))) if real else 1
    tries = []  # several versions, the best is kept and the others stay under "Edit" to pick from
    for t in range(takes):
        _step(on_tick, f"Version {t + 1} of {takes}")
        rel, sd, qc = _best_of(db, lambda sd: generate_image(db, project, prompt, [base_path] if base_path else [],
                                                             f"projects/{project.id}/characters",
                                                             sd, f"{character.name} master {t + 1}/{takes}", on_tick,
                                                             ref_labels=[character.name if own else base.name]
                                                             if base_path else None,
                                                             avoid=extra_negative([character]), best=True),
                               lambda path: _real_proportions(check_image(path, [base_path] if base_path else None,
                                                                          hide_face=hidden), path),
                               seed + t * 7919, 1)
        tries.append((rel, sd, qc, _master_score(storage.abs_path(rel), qc, hidden)))
    tries.sort(key=lambda x: x[3])  # best last, so it is also the newest
    for rel, sd, qc, score in tries:
        a = Asset(project_id=project.id, kind="master", path=rel,
                  meta={"prompt": prompt, "character_id": character.id, "backend": runtime_value(db, "gen_backend"),
                        "seed": sd, "take_score": round(score, 3), **({"quality": qc} if qc else {}),
                        **({"kept_face_of": own.id} if own else {})})
        db.add(a)
        db.flush()
    best = a
    if real and _truthy(runtime_value(db, "auto_fix")) and image_model(db).startswith("qwen"):
        _step(on_tick, "Touch-up of the best version")
        fixed = spot_fix(db, project, character, storage.abs_path(best.path), on_tick)
        if fixed:
            best = Asset(project_id=project.id, kind="master", path=fixed,
                         meta={**best.meta, "fixed_from": best.id})
            db.add(best)
            db.flush()
    character.master_asset_id = best.id  # newest becomes the master; older ones stay under "Edit"
    character.approved = False  # a new face needs your OK before the one-click episode uses it
    character.lora_status = ""  # and a new trained face
    db.commit()
    return best.id


PLATE_NEGATIVE = ("people, person, man, woman, girl, boy, child, crowd, character, figure, face, portrait, "
                  "silhouette, passenger, pedestrian, mannequin, statue of a person, reflection of a person, "
                  "hands, body, hanfu, jewellery, earrings, necklace, hair ornament, "
                  "text, letters, writing, words, gibberish text, fake characters, chinese characters, kanji, "
                  "readable signs, captions, watermark, logo")
PLATE_VERSION = 2  # place pictures made before the no-people fix are made again by the one-click button


def plate_is_old(db: Session, loc) -> bool:
    a = db.get(Asset, loc.plate_asset_id) if loc.plate_asset_id else None
    return a is None or is_placeholder(db, a.id) or (a.meta or {}).get("plate_v", 1) < PLATE_VERSION


def check_plate(path: Path):
    """A place picture must be empty: any visible face means it is made again."""
    qc = check_image(path)
    if qc.ok and face_features(path):
        qc.fail("a person is in the place picture", 1.0)
    return qc


def location_plate(db: Session, loc, seed: int | None = None, on_tick=None) -> int:
    """The empty place (no people), made once and used as the background reference for its shots."""
    project = loc.project
    look = get_look(project)
    # Only the look's place words: the character words (faces, jewellery, embroidered clothes) pulled a person in
    prompt = (f"Empty background plate of {loc.name}: {loc.description}. Completely deserted, nobody there, "
              "no people, no person, no figure, no face, no silhouette, signs and posters are plain shapes and "
              "colours with no readable writing, wide establishing shot at eye level, "
              f"everything sharp and clearly visible, {look.get('plate', look['image'])}")
    seed = seed if seed is not None else random.randint(1, 2**30)
    rel, seed, qc = _best_of(db, lambda sd: generate_image(db, project, prompt, [], f"projects/{project.id}/locations",
                                                           sd, f"{loc.name} plate", on_tick, best=True,
                                                           avoid=PLATE_NEGATIVE),
                             check_plate, seed, 2)
    a = Asset(project_id=project.id, kind="location", path=rel,
              meta={"prompt": prompt, "location_id": loc.id, "seed": seed, "plate_v": PLATE_VERSION,
                    "backend": runtime_value(db, "gen_backend"), **({"quality": qc} if qc else {})})
    db.add(a)
    db.flush()
    loc.plate_asset_id = a.id
    db.commit()
    return a.id


def younger_self(db: Session, character: Character) -> Character | None:
    """The same person's other character (Yuto at 18 for Yuto at 30) when it has a real master face."""
    key = same_person_key(character.key)
    if not key:
        return None
    other = db.query(Character).filter(Character.project_id == character.project_id,
                                       Character.key == key).first()
    if not other or not other.master_asset_id or is_placeholder(db, other.master_asset_id) \
            or is_toy_picture(db.get(Asset, other.master_asset_id)):
        return None
    return other


def _age_gap(base: Character, character: Character) -> str:
    a, b = str((base.sheet or {}).get("age", "")), str((character.sheet or {}).get("age", ""))
    if a.isdigit() and b.isdigit() and int(b) > int(a):
        return f"{int(b) - int(a)} years older, aged {b}"
    return f"aged {b}" if b else "at a different age"


def _real_proportions(qc, path: Path):
    """Fail a full-body character picture with a cartoon big head (chibi, toy, Pixar-like proportions)."""
    if not qc.ok:
        return qc
    try:
        from .quality import BIG_HEAD, face_boxes, face_to_body

        faces = face_boxes(path)
        box = subject_box(path)
        if faces and box:
            ratio = face_to_body(faces[0][3], box[3] - box[1])
            qc.details["head_ratio"] = ratio
            if ratio > BIG_HEAD:
                qc.fail("cartoon big head: the body must have real adult proportions", 1.0)
    except Exception:  # noqa: BLE001
        pass
    return qc


# Words that only the retired toy-like looks put into a prompt: such a picture is never used as a face reference
TOY_MARKERS = ("soft 3D animated film", "smooth stylized 3D skin", "Unreal Engine look", "pixar", "chibi")


def is_toy_picture(a: Asset | None) -> bool:
    prompt = ((a.meta or {}).get("prompt") or "") if a else ""
    return any(m.lower() in prompt.lower() for m in TOY_MARKERS)


def _master_score(path: Path, qc: dict, hidden: bool) -> float:
    """Rank versions of a master: passes the check, one clear face (none for a hidden face), sharp."""
    from .quality import face_features

    score = float((qc or {}).get("score", 1.0))
    try:
        n = len(face_features(path))
    except Exception:  # noqa: BLE001
        n = -1
    if n >= 0:
        score += (0.5 if n == 0 else -0.5) if hidden else (0.5 if n == 1 else -0.3)
    sharp = float((qc or {}).get("sharpness", 0) or 0)
    return score + min(sharp, 400.0) / 4000.0


FIX_PROMPT = ("Keep picture 1 exactly as it is: the same person, face, age, hair, body, pose, outfit, "
              "background, lighting, colours and framing. Only repair small flaws: hands with five natural "
              "fingers, intact unbroken glasses lenses and frames, clean symmetrical eyes and teeth, crisp "
              "clean details. Change nothing else")


def spot_fix(db: Session, project: Project, character: Character, path: Path, on_tick=None) -> str | None:
    """Repair small flaws in a finished picture without redrawing it (an edit pass on the picture itself).
    Returns the repaired picture, or None when the repair changed the person or failed the check."""
    from .quality import face_similarity

    hidden = hidden_face(character.sheet)
    try:
        rel = generate_image(db, project, FIX_PROMPT, [path], f"projects/{project.id}/characters", None,
                             f"{character.name} touch-up", on_tick, ref_labels=[character.name],
                             avoid=extra_negative([character]), best=True)
    except Exception as e:  # noqa: BLE001  (the unfixed picture is fine to keep)
        log.warning("Touch-up of %s failed: %s", character.name, e)
        return None
    out = storage.abs_path(rel)
    qc = check_image(out, hide_face=hidden)
    if not qc.ok:
        log.info("Touch-up of %s failed the check (%s), keeping the original", character.name, qc.problems)
        return None
    if not hidden:
        sim = face_similarity(out, path)
        if sim is not None and sim < 0.5:
            log.info("Touch-up changed %s's face (%.2f), keeping the original", character.name, sim)
            return None
    return rel

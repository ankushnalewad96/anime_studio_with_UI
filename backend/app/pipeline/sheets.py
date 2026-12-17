"""Character sheets: every visible detail of a character written down once, then added to every
picture, every clip and the face training, so the character looks the same in every frame."""
from __future__ import annotations

import re

# (key, label, hint) in the order they are written into prompts
FIELDS: list[tuple[str, str, str]] = [
    ("age", "Age", "18"),
    ("ethnicity", "Ethnicity / origin look", "Japanese"),
    ("height_cm", "Height (cm)", "176"),
    ("build", "Body, build and muscles", "slim, narrow shoulders, light lean muscle"),
    ("skin", "Skin", "fair warm skin, smooth with subtle texture"),
    ("face_shape", "Face shape", "oval face, defined cheekbones"),
    ("eyes", "Eyes", "almond-shaped warm dark brown eyes, double eyelids"),
    ("brows", "Eyebrows", "thick straight dark brows"),
    ("nose", "Nose", "straight, defined nose with a narrow bridge"),
    ("lips", "Mouth and lips", "medium lips, gentle smile line"),
    ("ears", "Ears", "small ears set level with the eyes, close to the head"),
    ("jaw", "Jaw and chin", "strong clean jawline, slightly pointed chin"),
    ("hair", "Hair (colour, length, style)", "thick dark brown-black hair, messy with a cowlick at the crown"),
    ("facial_hair", "Facial hair", "clean-shaven"),
    ("marks", "Marks (moles, scars)", "small mole under the left eye"),
    ("accessories", "Always wears", "thin round wire-frame glasses, silver watch on the left wrist"),
    ("colors", "Colour chart (fixed colours)", "hair: near-black brown #1c1612; eyes: dark grey #4a4f55; overshirt: beige #d8c7a6"),
    ("outfit", "Main outfit (colours and materials)", "beige cotton overshirt over a white T-shirt, black jeans"),
    ("other_outfits", "Other outfits (one per line: name: description)", "sleep: plain white T-shirt"),
]
IDENTITY = [k for k, *_ in FIELDS if k not in ("outfit", "other_outfits")]


def _clean(v) -> str:
    return " ".join(str(v or "").split()).strip(" ,.")


def identity_text(sheet: dict | None) -> str:
    """Face and body, always the same (no clothes)."""
    if not sheet:
        return ""
    parts = [HIDDEN_FACE] if hidden_face(sheet) else []
    for k in IDENTITY:
        v = _clean(sheet.get(k))
        if not v:
            continue
        if k == "ethnicity":
            group = _ETHNIC_GROUP.get(v.lower())
            v = f"{v} person with natural {v} facial features" + (f" ({group} features)" if group else "")
        elif k == "marks" and re.search(r"mole|scar|freckle", v, re.I) and not re.search(r"^(flawless|no )", v, re.I):
            v = f"{v} (always clearly visible on the face, even in wide shots)"
        elif k == "age":
            v = f"{v} years old" + (f", youthful {v}-year-old face" if v.isdigit() and int(v) < 25 else "")
        elif k == "height_cm":
            v = f"{v} cm tall"
        elif k == "colors":  # picture models follow colour names; the #codes are for people
            body, worn = _split_colors(v)
            v = (f"exact fixed colours ({body})" if body else "") + \
                (f"{', ' if body else ''}main outfit colours when worn ({worn})" if worn else "")
            if not v:
                continue
        parts.append(v)
    return ", ".join(parts)


_ETHNIC_GROUP = {"japanese": "East Asian", "chinese": "East Asian", "korean": "East Asian"}

_BODY = ("hair", "eye", "skin", "brow", "lip", "shadow", "beard")


def _split_colors(v: str) -> tuple[str, str]:
    body, worn = [], []
    for part in v.split(";"):
        part = re.sub(r"\s*#[0-9a-fA-F]{6}", "", part).strip()
        if part:
            (body if any(w in part.split(":")[0].lower() for w in _BODY) else worn).append(part)
    return ", ".join(body), ", ".join(worn)


def outfits(sheet: dict | None) -> dict[str, str]:
    out = {}
    for line in str((sheet or {}).get("other_outfits") or "").splitlines():
        if ":" in line:
            name, desc = line.split(":", 1)
            if _clean(name) and _clean(desc):
                out[_clean(name).lower()] = _clean(desc)
    return out


def sheet_text(name: str, sheet: dict | None, with_outfit: bool = True) -> str:
    ident = identity_text(sheet)
    if not ident:
        return ""
    outfit = _clean((sheet or {}).get("outfit")) if with_outfit else ""
    return f"{name}: {ident}" + (f", wearing {outfit}" if outfit else "")


def shot_details(chars) -> str:
    """The block added to a shot's picture prompt: each character's locked face and body.
    The shot's own text still decides the clothes (a shot may show sleepwear, a suit...)."""
    blocks = [sheet_text(c.name, c.sheet, with_outfit=False) for c in chars if getattr(c, "sheet", None)]
    blocks = [b for b in blocks if b]
    if not blocks:
        return ""
    return ("Exact character details, identical in every frame: " + "; ".join(blocks) +
            ". Highly detailed face, eyes, nose, ears, hair strands, hands with five fingers, fabric texture")


# Suggested sheets for the characters of "My Second First Year" (keys from the production pack)
SUGGESTED: dict[str, dict[str, str]] = {
    "Y18": {
        "colors": "hair: near-black brown #1c1612; eyes: dark grey #4a4f55; skin: warm fair #e8c4a8; overshirt: beige #d8c7a6; T-shirt: white #f4f4f2; jeans: black #1d1d20; bag: olive #5b5f3a; watch: silver",
        "age": "18", "ethnicity": "Japanese", "height_cm": "180",
        "build": "tall and slim with natural healthy proportions, straight shoulders, lean and fit but not muscular, long legs, upright relaxed posture",
        "skin": "clear flawless fair warm skin with subtle natural texture",
        "face_shape": "handsome youthful oval face, high defined cheekbones, perfectly symmetrical",
        "eyes": "attractive almond-shaped warm dark grey eyes, double eyelids, long dark lashes",
        "brows": "thick straight dark brows",
        "nose": "straight, defined nose with a narrow bridge",
        "lips": "well-shaped medium lips, warm gentle smile",
        "ears": "small ears level with the eyes, close to the head",
        "jaw": "sharp clean V-line jaw, refined chin",
        "hair": "thick glossy dark brown-black hair, stylish textured messy cut, swept back at the sides, light cowlick at the crown",
        "facial_hair": "clean-shaven, smooth chin and upper lip",
        "marks": "exactly one small mole just below the left eye, no other moles or marks",
        "accessories": "thin round silver wire-frame glasses, silver watch with a cracked glass face on the left wrist",
        "outfit": ("beige cotton button-up overshirt with two chest pockets and rolled sleeves over a white T-shirt, "
                   "black slim jeans, white-grey sneakers, olive canvas crossbody bag"),
        "other_outfits": "sleep: plain white T-shirt and grey sweatpants",
    },
    "Y30": {
        "colors": "hair: near-black brown #1c1612; eyes: dark grey #4a4f55; skin: dull fair #dcbba0; shirt: white #eeeeea; tie: grey #6b6e73; suit: dark grey #3a3d42; watch: silver",
        "age": "30", "ethnicity": "Japanese", "height_cm": "180",
        "build": "tall, broad shoulders, still fit but tired posture, slightly slumped",
        "skin": "fair skin, a little dull, faint dark circles under the eyes",
        "face_shape": "handsome mature oval face, same high cheekbones as at 18",
        "eyes": "attractive almond-shaped warm dark grey eyes, tired heavy lids",
        "brows": "thick straight dark brows",
        "nose": "straight, defined nose with a narrow bridge",
        "lips": "well-shaped medium lips, downturned corners",
        "ears": "small ears level with the eyes, close to the head",
        "jaw": "sharp clean jawline",
        "hair": "thick dark brown-black hair, messy, cowlick at the crown",
        "facial_hair": "short neatly groomed beard",
        "marks": "exactly one small mole just below the left eye, no other moles or marks",
        "accessories": "thin round silver wire-frame glasses, silver watch with a cracked glass face on the left wrist",
        "outfit": "white dress shirt, loosened grey tie, well-cut dark grey suit",
        "other_outfits": "",
    },
    "AYANE": {
        "colors": "hair: glossy black #0e0d12; eyes: violet #7b5cc4; skin: porcelain #f3dccd; blouse: white #f7f5f2; skirt: navy #1f2a4a; choker: black velvet; earring: pearl white",
        "age": "18", "ethnicity": "Japanese", "height_cm": "168",
        "build": "tall slender elegant figure, long neck, graceful straight posture, slim toned arms, long legs, ideal proportions",
        "skin": "flawless luminous porcelain skin with subtle texture",
        "face_shape": "breathtakingly beautiful soft heart-shaped face, delicate high cheekbones, perfectly symmetrical",
        "eyes": "large almond-shaped violet eyes with long lashes",
        "brows": "defined, softly arched dark brows",
        "nose": "refined straight nose with a small tip",
        "lips": "full soft natural rose lips, gentle closed-mouth smile",
        "ears": "small delicate ears, left ear with a single pearl earring",
        "jaw": "soft narrow jaw, small chin",
        "hair": "long straight glossy black hair to the waist with blunt bangs",
        "facial_hair": "",
        "marks": "flawless clear skin, no moles, freckles or marks",
        "accessories": "a single pearl stud earring on the left ear only (right ear bare), black velvet ribbon choker",
        "outfit": "white high-neck silk blouse, navy pleated midi skirt, black leather loafers",
        "other_outfits": "",
    },
    "MIO": {
        "colors": "hair: auburn #9a4a2a; eyes: leaf green #4f9a3c; skin: light sun-kissed #eac2a0; cardigan: mustard #c99a2e; T-shirt: white; shorts: denim blue #5b7aa6; tights: black; sneakers: red #c4302b; hair clip: yellow #f2c230",
        "age": "18", "ethnicity": "Japanese", "height_cm": "160",
        "build": "petite, slim and sporty, toned runner's legs, graceful energetic posture, ideal proportions",
        "skin": "clear glowing sun-kissed skin with a few faint freckles on the nose",
        "face_shape": "very pretty youthful oval face, soft cheeks, perfectly symmetrical",
        "eyes": "big round leaf-green eyes",
        "brows": "light auburn brows",
        "nose": "small button nose",
        "lips": "small lips, wide bright grin",
        "ears": "small ears, hair tucked behind the left ear",
        "jaw": "soft rounded jaw",
        "hair": "short side-swept auburn bob",
        "facial_hair": "",
        "marks": "small white bandage on the right index finger only, no moles or other marks",
        "accessories": "one yellow star-shaped hair clip on the right side only",
        "outfit": "oversized mustard knit cardigan over a white T-shirt, denim shorts over black tights, red canvas sneakers",
        "other_outfits": "",
    },
    "SHUN": {
        "colors": "hair: dark brown #2b1e16; eyes: black #151515; skin: fair cool #ecd2c2; blazer: navy #1e2846; shirt: light blue #b8cde6; trousers: grey #6e7076; glasses: silver",
        "age": "19", "ethnicity": "Japanese", "height_cm": "184",
        "build": "tall and slim, broad straight shoulders, lean athletic muscle, ideal proportions",
        "skin": "fair cool-toned skin",
        "face_shape": "strikingly handsome long narrow face, high cheekbones, perfectly symmetrical",
        "eyes": "sharp narrow black eyes",
        "brows": "straight dark brows",
        "nose": "long straight high-bridged nose",
        "lips": "thin lips, faint smirk",
        "ears": "medium ears, slightly visible under the hair",
        "jaw": "sharp angular jaw",
        "hair": "neat side-parted dark brown hair",
        "facial_hair": "clean-shaven, smooth chin and upper lip",
        "marks": "flawless clear skin, no moles or marks",
        "accessories": "thin silver rectangular glasses",
        "outfit": "navy wool blazer over a light blue shirt, grey trousers, brown leather shoes",
        "other_outfits": "",
    },
}


SUGGESTED["STRANGER"] = {
        "colors": "coat: charcoal #2f3033; gloves: black #111111; trousers: black; shadow over the face: pure black",
    "age": "about 40", "height_cm": "190",
    "build": "tall and lean, broad straight shoulders, still upright posture",
    "face_shape": "face always hidden in deep shadow, only a sharp chin and a thin smile visible",
    "hair": "hidden under the shadow of the collar",
    "accessories": "black leather gloves",
    "outfit": "long charcoal wool coat with a high collar, black trousers, black leather shoes",
}


# The same person at another age: this character's face is made FROM the other one's approved master
SAME_PERSON = {"Y30": "Y18"}


def same_person_key(key: str) -> str | None:
    return SAME_PERSON.get((key or "").upper())


def suggested_sheet(key: str) -> dict[str, str] | None:
    return SUGGESTED.get((key or "").upper())


# Earlier suggestions that turned out wrong: a sheet still holding one of these gets the new suggestion
OLD_SUGGESTIONS: dict[tuple[str, str], set[str]] = {
    ('Y18', 'facial_hair'): {'light stubble on the jaw'},
    ('Y18', 'build'): {'slim and slightly hunched, narrow shoulders, light lean muscle, long legs', 'slim and slightly hunched, narrow shoulders, thin arms, not muscular, long legs', "tall athletic swimmer's build, broad straight shoulders, narrow waist, toned lean muscle (not bulky), long legs, ideal proportions, confident posture"},
    ('Y18', 'marks'): {'small mole under the left eye'},
    ('Y18', 'height_cm'): {'176', '182'},
    ('Y18', 'skin'): {'fair warm skin with subtle natural texture'},
    ('Y18', 'face_shape'): {'oval face, defined cheekbones'},
    ('Y18', 'eyes'): {'almond-shaped warm dark grey eyes, double eyelids'},
    ('Y18', 'lips'): {'medium lips, soft shy smile'},
    ('Y18', 'jaw'): {'strong clean jawline, slightly pointed chin'},
    ('Y18', 'hair'): {'thick dark brown-black hair, messy, swept back at the sides, cowlick at the crown'},
    ('Y30', 'height_cm'): {'176'},
    ('Y30', 'build'): {'softer heavier build, rounded shoulders, slight belly, no visible muscle'},
    ('Y30', 'skin'): {'fair skin, tired and dull, dark circles under the eyes'},
    ('Y30', 'face_shape'): {'fuller oval face, same cheekbones as at 18'},
    ('Y30', 'eyes'): {'almond-shaped warm dark grey eyes, tired heavy lids'},
    ('Y30', 'lips'): {'medium lips, downturned corners'},
    ('Y30', 'jaw'): {'strong jawline softened by weight'},
    ('Y30', 'facial_hair'): {'neatly trimmed full beard'},
    ('Y30', 'marks'): {'small mole under the left eye'},
    ('Y30', 'outfit'): {'wrinkled white dress shirt, loosened grey tie, cheap dark grey suit'},
    ('AYANE', 'height_cm'): {'165'},
    ('AYANE', 'build'): {'slender and graceful, long neck, straight posture, slim toned arms'},
    ('AYANE', 'face_shape'): {'soft heart-shaped face, delicate cheekbones'},
    ('AYANE', 'skin'): {'luminous porcelain skin with subtle texture'},
    ('MIO', 'height_cm'): {'155'},
    ('MIO', 'build'): {"petite and sporty, toned runner's legs, energetic posture"},
    ('MIO', 'face_shape'): {'round face, soft cheeks'},
    ('MIO', 'skin'): {'light sun-kissed skin with a few faint freckles on the nose'},
    ('SHUN', 'build'): {'tall and slim, straight shoulders, lean athletic muscle'},
    ('SHUN', 'face_shape'): {'long narrow face, high cheekbones'},
    ('AYANE', 'accessories'): {'single pearl earring on the left ear only, black velvet ribbon choker'},
    ('AYANE', 'lips'): {'full soft rose lips'},
    ('MIO', 'marks'): {'small bandage on the right index finger'},
    ('MIO', 'accessories'): {'yellow star hair clip on the right side'},
    ('SHUN', 'facial_hair'): {'clean-shaven'},
}


def clean_shaven(sheet: dict | None) -> bool:
    v = _clean((sheet or {}).get("facial_hair")).lower()
    return "clean" in v or "no beard" in v


def hidden_face(sheet: dict | None) -> bool:
    """A character whose face is never shown (the stranger): only the chin and mouth may be seen."""
    v = " ".join(_clean((sheet or {}).get(k)).lower() for k in ("face_shape", "hair"))
    return "hidden" in v or "shadow over the face" in _clean((sheet or {}).get("colors")).lower()


HIDDEN_FACE = ("face completely hidden in deep black shadow from the nose up, eyes never visible, "
               "only the chin and a thin smile can be seen")


def _young(sheet: dict | None) -> bool:
    v = _clean((sheet or {}).get("age"))
    return v.isdigit() and int(v) < 25


def _marks_fixed(sheet: dict | None) -> bool:
    v = _clean((sheet or {}).get("marks")).lower()
    return "no moles" in v or "no other" in v or "exactly one" in v


def extra_negative(characters) -> str:
    """Words to keep out of the picture for these characters (beards on a clean-shaven face, extra moles,
    a face that must stay hidden)."""
    sheets = [getattr(c, "sheet", None) for c in characters or []]
    parts = []
    bearded = any(_clean((s or {}).get("facial_hair")) and not clean_shaven(s) for s in sheets)
    if any(clean_shaven(s) for s in sheets) and not bearded:
        parts.append("beard, stubble, goatee, mustache, facial hair")
    if any(_young(s) for s in sheets):
        parts.append("aged face, wrinkles, older looking, tired sagging skin")
    if any(_marks_fixed(s) for s in sheets):
        parts.append("extra moles, random marks, dots on the face or forehead, blemishes")
    if any(hidden_face(s) for s in sheets):
        parts.append("visible eyes, visible face, lit face, uncovered face, face in light")
    return ", ".join(parts)


def fill_missing(characters) -> bool:
    """Fill every empty field of every character's sheet from the suggestions, and replace old
    suggestions that were wrong. True if anything changed."""
    changed = False
    for c in characters:
        key = (c.key or "").upper()
        sug = suggested_sheet(key)
        if not sug:
            continue
        cur = dict(c.sheet or {})
        keep = {k: v for k, v in cur.items()
                if str(v).strip() and str(v).strip() not in OLD_SUGGESTIONS.get((key, k), set())}
        new = {**sug, **keep}
        if new != cur:
            c.sheet = new
            changed = True
    return changed

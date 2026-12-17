"""Character sheets: every visible detail of a character written down once, then added to every
picture, every clip and the face training, so the character looks the same in every frame."""
from __future__ import annotations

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
    parts = []
    for k in IDENTITY:
        v = _clean(sheet.get(k))
        if not v:
            continue
        if k == "age":
            v = f"{v} years old"
        elif k == "height_cm":
            v = f"{v} cm tall"
        parts.append(v)
    return ", ".join(parts)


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
        "age": "18", "ethnicity": "Japanese", "height_cm": "176",
        "build": "slim and slightly hunched, narrow shoulders, light lean muscle, long legs",
        "skin": "fair warm skin with subtle natural texture",
        "face_shape": "oval face, defined cheekbones",
        "eyes": "almond-shaped warm dark grey eyes, double eyelids",
        "brows": "thick straight dark brows",
        "nose": "straight, defined nose with a narrow bridge",
        "lips": "medium lips, soft shy smile",
        "ears": "small ears level with the eyes, close to the head",
        "jaw": "strong clean jawline, slightly pointed chin",
        "hair": "thick dark brown-black hair, messy, swept back at the sides, cowlick at the crown",
        "facial_hair": "light stubble on the jaw",
        "marks": "small mole under the left eye",
        "accessories": "thin round silver wire-frame glasses, silver watch with a cracked glass face on the left wrist",
        "outfit": ("beige cotton button-up overshirt with two chest pockets and rolled sleeves over a white T-shirt, "
                   "black slim jeans, white-grey sneakers, olive canvas crossbody bag"),
        "other_outfits": "sleep: plain white T-shirt and grey sweatpants",
    },
    "Y30": {
        "age": "30", "ethnicity": "Japanese", "height_cm": "176",
        "build": "softer heavier build, rounded shoulders, slight belly, no visible muscle",
        "skin": "fair skin, tired and dull, dark circles under the eyes",
        "face_shape": "fuller oval face, same cheekbones as at 18",
        "eyes": "almond-shaped warm dark grey eyes, tired heavy lids",
        "brows": "thick straight dark brows",
        "nose": "straight, defined nose with a narrow bridge",
        "lips": "medium lips, downturned corners",
        "ears": "small ears level with the eyes, close to the head",
        "jaw": "strong jawline softened by weight",
        "hair": "thick dark brown-black hair, messy, cowlick at the crown",
        "facial_hair": "neatly trimmed full beard",
        "marks": "small mole under the left eye",
        "accessories": "thin round silver wire-frame glasses, silver watch with a cracked glass face on the left wrist",
        "outfit": "wrinkled white dress shirt, loosened grey tie, cheap dark grey suit",
        "other_outfits": "",
    },
    "AYANE": {
        "age": "18", "ethnicity": "Japanese", "height_cm": "165",
        "build": "slender and graceful, long neck, straight posture, slim toned arms",
        "skin": "luminous porcelain skin with subtle texture",
        "face_shape": "soft heart-shaped face, delicate cheekbones",
        "eyes": "large almond-shaped violet eyes with long lashes",
        "brows": "defined, softly arched dark brows",
        "nose": "refined straight nose with a small tip",
        "lips": "full soft rose lips",
        "ears": "small delicate ears, left ear with a single pearl earring",
        "jaw": "soft narrow jaw, small chin",
        "hair": "long straight glossy black hair to the waist with blunt bangs",
        "facial_hair": "",
        "marks": "",
        "accessories": "single pearl earring on the left ear only, black velvet ribbon choker",
        "outfit": "white high-neck silk blouse, navy pleated midi skirt, black leather loafers",
        "other_outfits": "",
    },
    "MIO": {
        "age": "18", "ethnicity": "Japanese", "height_cm": "155",
        "build": "petite and sporty, toned runner's legs, energetic posture",
        "skin": "light sun-kissed skin with a few faint freckles on the nose",
        "face_shape": "round face, soft cheeks",
        "eyes": "big round leaf-green eyes",
        "brows": "light auburn brows",
        "nose": "small button nose",
        "lips": "small lips, wide bright grin",
        "ears": "small ears, hair tucked behind the left ear",
        "jaw": "soft rounded jaw",
        "hair": "short side-swept auburn bob",
        "facial_hair": "",
        "marks": "small bandage on the right index finger",
        "accessories": "yellow star hair clip on the right side",
        "outfit": "oversized mustard knit cardigan over a white T-shirt, denim shorts over black tights, red canvas sneakers",
        "other_outfits": "",
    },
    "SHUN": {
        "age": "19", "ethnicity": "Japanese", "height_cm": "184",
        "build": "tall and slim, straight shoulders, lean athletic muscle",
        "skin": "fair cool-toned skin",
        "face_shape": "long narrow face, high cheekbones",
        "eyes": "sharp narrow black eyes",
        "brows": "straight dark brows",
        "nose": "long straight high-bridged nose",
        "lips": "thin lips, faint smirk",
        "ears": "medium ears, slightly visible under the hair",
        "jaw": "sharp angular jaw",
        "hair": "neat side-parted dark brown hair",
        "facial_hair": "clean-shaven",
        "marks": "",
        "accessories": "thin silver rectangular glasses",
        "outfit": "navy wool blazer over a light blue shirt, grey trousers, brown leather shoes",
        "other_outfits": "",
    },
}


SUGGESTED["STRANGER"] = {
    "age": "about 40", "height_cm": "190",
    "build": "tall and lean, broad straight shoulders, still upright posture",
    "face_shape": "face always hidden in deep shadow, only a sharp chin and a thin smile visible",
    "hair": "hidden under the shadow of the collar",
    "accessories": "black leather gloves",
    "outfit": "long charcoal wool coat with a high collar, black trousers, black leather shoes",
}


def suggested_sheet(key: str) -> dict[str, str] | None:
    return SUGGESTED.get((key or "").upper())


def fill_missing(characters) -> bool:
    """Fill every empty field of every character's sheet from the suggestions. True if anything changed."""
    changed = False
    for c in characters:
        sug = suggested_sheet(c.key)
        if not sug:
            continue
        cur = dict(c.sheet or {})
        new = {**sug, **{k: v for k, v in cur.items() if str(v).strip()}}
        if new != cur:
            c.sheet = new
            changed = True
    return changed

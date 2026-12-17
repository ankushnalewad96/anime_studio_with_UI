"""Art looks for a series. A look replaces the style words written in the production pack
(which pushed pictures toward a cartoon / Pixar look) with tested words and a "don't" list."""
from __future__ import annotations

import re

LOOKS: dict[str, dict[str, str]] = {
    "donghua": {
        "name": "Realistic 3D donghua (cinematic, movie-quality 3D)",
        "image": (
            "breathtaking ultra-detailed 3D CG still from a premium Chinese 3D donghua drama, elegant beautiful "
            "mature faces with refined delicate features, natural-sized expressive eyes with detailed irises, "
            "flawless luminous porcelain skin with subtle texture, silky hair with fine individual strands, "
            "intricate jewelry and embroidered fabric details, soft dreamy cinematic lighting with gentle glow "
            "and bloom, rim light, atmospheric haze, rich cool cinematic color grading, shallow depth of field, "
            "realistic ideal human proportions, attractive idealized characters with perfect symmetrical features, "
            "masterpiece, film still, 16:9"
        ),
        "negative": (
            "pixar style, disney style, cartoon, chibi, big head, oversized eyes, round baby face, chubby cheeks, "
            "toy, clay, plastic skin, smooth skin without texture, flat shading, 2D, anime lineart, sketch, "
            "photo of a real person, lowres, blurry, jpeg artifacts, deformed hands, extra fingers, extra limbs, "
            "ugly, asymmetrical face, disproportionate body, short legs, bodybuilder, overly muscular, aged skin, "
            "wrinkles on young faces, random moles, text, subtitles, watermark, logo"
        ),
        "video": (
            "cinematic Chinese 3D donghua, realistic proportions and detailed skin and hair, fluid expressive "
            "character animation, lively clearly visible motion, consistent faces and outfits, cinematic lighting, "
            "smooth cinematic camera movement, sharp detailed frames"
        ),
        "video_negative": "pixar style, cartoon, chibi, big head, oversized eyes, plastic skin",
    },
    "soft3d": {
        "name": "Soft clean 3D (youthful, gentle, bright)",
        "image": (
            "high-quality soft 3D animated film still, clean youthful attractive characters with gentle refined "
            "features, natural-sized eyes with detailed irises, smooth clear skin with subtle texture, soft "
            "neat hair with fine strands, clean simple fabric with visible weave, soft diffused studio-like "
            "lighting, bright clean colours, gentle shadows, ideal natural human proportions, crisp sharp "
            "details, masterpiece, 16:9"
        ),
        "negative": (
            "chibi, big head, oversized eyes, toddler proportions, exaggerated caricature, 2D, anime lineart, "
            "sketch, photo of a real person, harsh contrast, heavy bloom, haze, grungy, gritty, aged skin, "
            "wrinkles on young faces, stubble on young faces, random moles, bodybuilder, overly muscular, "
            "asymmetrical face, cracked glasses, lowres, blurry, jpeg artifacts, deformed hands, extra fingers, "
            "extra limbs, text, subtitles, watermark, logo"
        ),
        "video": (
            "soft clean 3D animated film, consistent faces and outfits, fluid expressive character animation, "
            "lively clearly visible motion, soft lighting, smooth camera movement, sharp detailed frames"
        ),
        "video_negative": "chibi, big head, oversized eyes, harsh flicker, deformed face",
    },
}

# The style tail used in the production packs ("full 3D CGI animation render ... not real photo")
_PACK_STYLE = re.compile(r",?\s*(full 3D CGI animation render|3D CGI animation|Chinese 3D donghua style).*$",
                         re.IGNORECASE | re.DOTALL)
_CARTOON_WORDS = re.compile(r",?\s*(smooth stylized 3D skin|stylized 3D animation|stylized)\b", re.IGNORECASE)


def get_look(project) -> dict[str, str] | None:
    return LOOKS.get((getattr(project, "look", "") or "").strip())


def strip_pack_style(text: str) -> str:
    text = _PACK_STYLE.sub("", text)
    return _CARTOON_WORDS.sub("", text).strip().rstrip(",. ")

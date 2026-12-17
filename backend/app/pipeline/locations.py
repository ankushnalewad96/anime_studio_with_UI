"""Location sheets: every place in the series gets one fixed description and one "plate" picture
(the empty place, no people). Shots in that place use the plate as a reference picture and the
description as text, so the same dorm room or train looks the same in every shot, like a studio's
background sheets."""
from __future__ import annotations

import re

# Places of "My Second First Year": key -> (name, words that find it in a shot, fixed look)
LIBRARY: dict[str, tuple[str, str, str]] = {
    "TRAIN": ("Night train carriage", r"train (carriage|floor|seat)|on a train|night train|seat of an empty",
              "inside a modern Tokyo commuter train carriage at night, long rows of blue fabric bench seats on both "
              "sides, silver poles and hanging hand straps, cold white fluorescent ceiling lights, dark windows with "
              "city lights streaking past, clean grey floor"),
    "PLATFORM": ("Station platform", r"platform",
                 "an open-air Tokyo station platform at night, yellow tactile safety line along the edge, a round "
                 "station clock on a pillar, vending machine glowing at the back, cold overhead lights, tracks and "
                 "dark city beyond"),
    "DORM": ("Yuto's dorm room", r"dorm|bedroom|narrow bed|wardrobe mirror|pillow",
             "a small Japanese university dorm room, narrow single bed with white sheets against the left wall, "
             "a wooden desk and chair under the window, a corkboard above the desk, a tall wardrobe with a mirror, "
             "light wooden floor, cream walls, a window with a cherry blossom tree outside"),
    "GATE": ("University gate and cherry path", r"university gate|stone .*gate|cherry blossom trees in full bloom|"
             r"path lined with cherry|club booth",
             "the stone main gate of a Japanese university with its name plate, a wide paved path lined with pink "
             "cherry blossom trees in full bloom, petals on the ground, old brick buildings behind, bright spring sky"),
    "AUDITORIUM": ("University auditorium", r"auditorium|podium|stage",
                   "a large university auditorium, curved rows of dark red seats rising toward the back, a wooden "
                   "stage with a podium and microphone, a large banner and flower arrangements, warm stage spotlights"),
    "LECTURE": ("Lecture hall", r"lecture hall",
                "a bright university lecture hall, long wooden desks in tiers, a large blackboard at the front, "
                "tall windows with daylight"),
    "CAFE": ("Cafe", r"\bcafe\b|coffee shop",
             "a small cosy cafe, round wooden tables, warm pendant lamps, a large window streaked with rain"),
    "OFFICE": ("Office at night", r"office",
               "an open-plan Japanese office at night, rows of grey desks with monitors, stacks of paper, cold "
               "fluorescent light, dark windows with city lights"),
    "HALLWAY": ("University hallway", r"hallway|corridor",
                "a long university hallway, notice boards, tall windows with afternoon light, polished floor"),
    "TRACK": ("Running track", r"running track|track at sunset",
              "a red university running track with white lane lines, green field inside, low stands, sunset sky"),
    "STREET": ("Rainy street at night", r"street",
               "a narrow Tokyo side street at night, a single streetlight, wet asphalt with reflections, closed shops"),
    "HOSPITAL": ("Hospital room", r"hospital",
                 "a quiet hospital room, a white bed with rails, a window with soft daylight, a monitor beside the bed"),
}


NONE = "-"  # a shot you set to "no fixed place"


def detect(prompt: str) -> str:
    """The location key for a shot, from the words in its prompt ("" when none fits)."""
    text = (prompt or "").lower()
    best, pos = "", None
    for key, (_, words, _) in LIBRARY.items():
        m = re.search(words, text)
        if m and (pos is None or m.start() < pos):  # the place named first in the prompt wins
            best, pos = key, m.start()
    return best


def fill_locations(db, project) -> bool:
    """Give every shot a location and every used location a sheet. True if anything changed."""
    from ..models import Location

    have = {loc.key: loc for loc in project.locations}
    changed = False
    for ep in project.episodes:
        for s in ep.shots:
            if s.location is None or s.location == "":
                key = detect(s.prompt)
                if key or s.location is None:
                    s.location = key
                    changed = True
            key = s.location
            if key and key != NONE and key not in have and key in LIBRARY:
                name, _, desc = LIBRARY[key]
                loc = Location(key=key, name=name, description=desc)
                project.locations.append(loc)
                have[key] = loc
                changed = True
    return changed


def location_of(db, shot):
    from ..models import Location

    if not shot.location or shot.location == NONE:
        return None
    return db.query(Location).filter(Location.project_id == shot.episode.project_id,
                                     Location.key == shot.location).first()

"""Load "My Second First Year" Episode 1 so you can start straight away.

    python -m app.seed [path/to/production_pack.md]
"""
import sys
from pathlib import Path

from .db import init_db, session_scope
from .models import Project
from .services import import_pack

DEFAULT = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"
VIDEO_STYLE = ("3D CGI animation, Chinese 3D donghua style, smooth natural motion, consistent character, "
               "cinematic lighting, stable camera")

if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    if not path.exists():
        path = Path("/app/episodes/ep01/production_pack.md")
    init_db()
    with session_scope() as db:
        p = db.query(Project).filter(Project.name == "My Second First Year").first()
        if p and p.episodes:
            print(f"Already loaded (project {p.id}). Nothing to do.")
            sys.exit(0)
        if not p:
            p = Project(name="My Second First Year", style_suffix="", video_style=VIDEO_STYLE)
            db.add(p)
            db.flush()
        ep = import_pack(db, p, path.read_text(encoding="utf-8"))
        print(f"Loaded project {p.id}, episode {ep.number}: {len(ep.shots)} shots, {len(ep.lines)} lines, "
              f"{len(p.characters)} characters")

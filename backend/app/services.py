"""Create a project's characters, voices and an episode from a production pack."""
from sqlalchemy.orm import Session

from .importers.production_pack import parse_production_pack
from .models import Character, Episode, Line, Project, Short, Shot, Speaker
from .pipeline.voice import DEFAULT_VOICES


def import_pack(db: Session, project: Project, text: str, episode_number: int | None = None) -> Episode:
    pack = parse_production_pack(text)
    if not pack.shots:
        raise ValueError("No shots found. Is this a production pack (lines like 'Shot 1 · ... · Upload: Y30')?")
    if pack.style_suffix and not project.style_suffix:
        project.style_suffix = pack.style_suffix
    existing = {c.key for c in project.characters}
    for c in pack.characters:
        if c.key not in existing:
            project.characters.append(Character(key=c.key, name=c.name, description=c.description, aliases=c.aliases))
    from .pipeline.sheets import fill_missing

    fill_missing(project.characters)
    names = {s.name for s in project.speakers}
    for sp in sorted({ln.speaker for ln in pack.lines if ln.speaker}):
        if sp not in names:
            project.speakers.append(Speaker(name=sp, voice=DEFAULT_VOICES.get(sp, "am_michael"), speed=1.0))
    number = episode_number or (max([e.number for e in project.episodes], default=0) + 1)
    ep = Episode(number=number, title=pack.episode_title or pack.title)
    project.episodes.append(ep)
    for s in pack.shots:
        ep.shots.append(Shot(number=s.number, scene_number=s.scene_number, scene_title=s.scene_title,
                             quote=s.quote, prompt=s.prompt, refs=s.refs, animate=s.animate,
                             motion_prompt=s.motion_prompt, memory=s.memory, overlay_text=s.overlay_text,
                             reuse_of=s.reuse_of, min_duration=s.min_duration, notes=s.notes, selected_images=[],
                             action=s.action, end_prompt=s.end_prompt))
    for ln in pack.lines:
        ep.lines.append(Line(shot_number=ln.shot_number, order=ln.order, speaker=ln.speaker, kind=ln.kind,
                             text=ln.text, words=[]))
    for sh in pack.shorts:
        ep.shorts.append(Short(title=sh.title, shot_numbers=sh.shot_numbers, end_text=sh.end_text))
    db.flush()
    from .pipeline.locations import fill_locations

    fill_locations(db, project)
    db.commit()
    db.refresh(ep)
    return ep

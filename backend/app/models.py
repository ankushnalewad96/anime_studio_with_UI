"""Database tables.

Project  -> the series ("My Second First Year")
  Character  a look that must stay consistent (Y18, Y30, Ayane...), with a master picture
  Speaker    a voice (Yuto, Ayane, Boss...) mapped to a TTS voice
  Episode -> Shot (one picture/clip on screen) and Line (one spoken line under a shot)
Asset      any file the pipeline makes or you upload (images, clips, audio, renders)
Job        one unit of background work (generate image, animate, voice, render)
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    style_suffix: Mapped[str] = mapped_column(Text, default="")
    video_style: Mapped[str] = mapped_column(Text, default="")
    # Art look (see pipeline/looks.py); "" = use the style words from the production pack as written
    look: Mapped[str] = mapped_column(String(30), default="donghua")
    # Dub languages besides English, e.g. ["zh", "hi", "ta", "te", "bn"]
    languages: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    characters: Mapped[list["Character"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    speakers: Mapped[list["Speaker"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    episodes: Mapped[list["Episode"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    locations: Mapped[list["Location"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Character(Base):
    __tablename__ = "characters"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(50))  # e.g. Y18, AYANE
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")  # the character block used in prompts
    aliases: Mapped[list] = mapped_column(JSON, default=list)  # names used on "Upload:" lines
    master_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id", ondelete="SET NULL"), nullable=True)
    # You approved this master picture's face: the one-click episode only starts with approved faces
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    # Every visible detail (face, nose, ears, height, build, outfits...), see pipeline/sheets.py
    sheet: Mapped[dict] = mapped_column(JSON, default=dict)
    turnaround_asset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # front/side/back sheet picture
    expressions_asset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # expression sheet picture
    # Trained face (LoRA): file name on the pod, backup copy on this PC, "" / training / ready / failed
    lora_file: Mapped[str] = mapped_column(String(200), default="")
    lora_local: Mapped[str] = mapped_column(Text, default="")
    lora_status: Mapped[str] = mapped_column(String(20), default="")

    project: Mapped[Project] = relationship(back_populates="characters")
    master_asset: Mapped["Asset | None"] = relationship(foreign_keys=[master_asset_id])


class Location(Base):
    """A place in the series with one fixed look and an empty "plate" picture (no people)."""
    __tablename__ = "locations"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    plate_asset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ambience: Mapped[str] = mapped_column(Text, default="")  # the room sound, e.g. "train rumble, rails clacking"
    ambience_asset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    project: Mapped[Project] = relationship(back_populates="locations")


class Speaker(Base):
    __tablename__ = "speakers"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    voice: Mapped[str] = mapped_column(String(100), default="am_michael")
    speed: Mapped[float] = mapped_column(Float, default=1.0)
    gender: Mapped[str] = mapped_column(String(10), default="")  # male | female
    # Voice per language on the voice server: {"en": {"engine": "qwen", "speaker": "Aiden"}, "hi": {...}}
    voices: Mapped[dict] = mapped_column(JSON, default=dict)

    project: Mapped[Project] = relationship(back_populates="speakers")


class Episode(Base):
    __tablename__ = "episodes"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(300), default="")
    music_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id", ondelete="SET NULL"), nullable=True)
    # Scene music: {"<scene number>": {"mood": "...", "asset_id": 12}}
    music_plan: Mapped[dict] = mapped_column(JSON, default=dict)
    directed: Mapped[bool] = mapped_column(Boolean, default=False)  # the director pass has been applied
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    project: Mapped[Project] = relationship(back_populates="episodes")
    shots: Mapped[list["Shot"]] = relationship(
        back_populates="episode", cascade="all, delete-orphan", order_by="Shot.number"
    )
    lines: Mapped[list["Line"]] = relationship(
        back_populates="episode", cascade="all, delete-orphan", order_by="(Line.shot_number, Line.order)"
    )
    shorts: Mapped[list["Short"]] = relationship(back_populates="episode", cascade="all, delete-orphan")


class Shot(Base):
    __tablename__ = "shots"
    id: Mapped[int] = mapped_column(primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episodes.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    scene_number: Mapped[int] = mapped_column(Integer, default=1)
    scene_title: Mapped[str] = mapped_column(String(300), default="")
    quote: Mapped[str] = mapped_column(Text, default="")
    prompt: Mapped[str] = mapped_column(Text, default="")
    refs: Mapped[list] = mapped_column(JSON, default=list)  # character keys
    animate: Mapped[bool] = mapped_column(Boolean, default=False)
    motion_prompt: Mapped[str] = mapped_column(Text, default="")
    memory: Mapped[bool] = mapped_column(Boolean, default=False)  # flashback colour filter
    overlay_text: Mapped[str] = mapped_column(Text, default="")
    reuse_of: Mapped[int | None] = mapped_column(Integer, nullable=True)  # reuse another shot's pictures
    min_duration: Mapped[float] = mapped_column(Float, default=0.0)
    notes: Mapped[str] = mapped_column(Text, default="")
    # Fight / action shot: None = decide from the prompt words (punch, kick, sword...)
    action: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    # Optional end pose: picture B shows how the move ends, and the AI clip moves from A to B
    end_prompt: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str | None] = mapped_column(String(50), nullable=True, default=None)  # Location.key
    camera: Mapped[str] = mapped_column(String(30), default="")  # camera move for the AI clip ("" = automatic)
    transition: Mapped[str] = mapped_column(String(10), default="")  # into this shot: "" / "cut" or "fade"
    # Chosen pictures (asset ids, shown back to back) and chosen clip
    selected_images: Mapped[list] = mapped_column(JSON, default=list)
    video_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id", ondelete="SET NULL"), nullable=True)

    episode: Mapped[Episode] = relationship(back_populates="shots")


class Line(Base):
    __tablename__ = "lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episodes.id", ondelete="CASCADE"))
    shot_number: Mapped[int] = mapped_column(Integer)
    order: Mapped[int] = mapped_column(Integer, default=0)
    speaker: Mapped[str] = mapped_column(String(100), default="")
    kind: Mapped[str] = mapped_column(String(20), default="voice")  # voice | title | sfx
    text: Mapped[str] = mapped_column(Text, default="")
    audio_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id", ondelete="SET NULL"), nullable=True)
    duration: Mapped[float] = mapped_column(Float, default=0.0)
    words: Mapped[list] = mapped_column(JSON, default=list)  # [{w, start, end}] from Whisper
    emotion: Mapped[str] = mapped_column(Text, default="")  # acting note, e.g. "tired, quiet"

    episode: Mapped[Episode] = relationship(back_populates="lines")
    dubs: Mapped[list["LineDub"]] = relationship(back_populates="line", cascade="all, delete-orphan")


class LineDub(Base):
    """One line translated and voiced in another language."""
    __tablename__ = "line_dubs"
    id: Mapped[int] = mapped_column(primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("lines.id", ondelete="CASCADE"), index=True)
    lang: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(Text, default="")
    emotion: Mapped[str] = mapped_column(Text, default="")
    edited: Mapped[bool] = mapped_column(Boolean, default=False)  # changed by hand: translation keeps it
    audio_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id", ondelete="SET NULL"), nullable=True)
    duration: Mapped[float] = mapped_column(Float, default=0.0)

    line: Mapped[Line] = relationship(back_populates="dubs")


class Short(Base):
    __tablename__ = "shorts"
    id: Mapped[int] = mapped_column(primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episodes.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(300), default="")
    shot_numbers: Mapped[list] = mapped_column(JSON, default=list)
    end_text: Mapped[str] = mapped_column(Text, default="")

    episode: Mapped[Episode] = relationship(back_populates="shorts")


class Asset(Base):
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(String(30))  # image | video | audio | render | subtitle | master | music
    path: Mapped[str] = mapped_column(String(500))  # relative to DATA_DIR
    shot_id: Mapped[int | None] = mapped_column(ForeignKey("shots.id", ondelete="CASCADE"), nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    type: Mapped[str] = mapped_column(String(50))
    queue: Mapped[str] = mapped_column(String(20), default="cpu")
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|done|failed
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON, nullable=True)

import os
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_settings = get_settings()
if _settings.database_url.startswith("sqlite"):
    _connect_args: dict = {"check_same_thread": False}
else:
    # psycopg 3 turns repeated queries into server-side prepared statements.
    # Turn that off: it breaks when a connection is shared after fork().
    _connect_args = {"prepare_threshold": None}
engine = create_engine(_settings.database_url, connect_args=_connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def _reset_pool_after_fork() -> None:
    # RQ runs every job in a forked child process. The child must not reuse the
    # parent's open database connections, or both talk over the same socket.
    engine.dispose(close=False)


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_pool_after_fork)


def get_db():
    """FastAPI dependency."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db() -> None:
    from . import models  # noqa: F401  (register tables)

    Base.metadata.create_all(engine)
    _add_missing_columns()


# Columns added after the first release. create_all() makes new tables but does not
# change old ones, so add them here (works on SQLite and Postgres).
_NEW_COLUMNS = {
    "shots": {"action": "BOOLEAN", "end_prompt": "TEXT DEFAULT ''", "location": "VARCHAR(50)", "camera": "VARCHAR(30) DEFAULT ''",
              "transition": "VARCHAR(10) DEFAULT ''"},
    "projects": {"languages": "JSON", "look": "VARCHAR(30) DEFAULT ''"},
    "characters": {"approved": "BOOLEAN DEFAULT FALSE", "sheet": "JSON", "turnaround_asset_id": "INTEGER", "expressions_asset_id": "INTEGER",
                   "lora_file": "VARCHAR(200) DEFAULT ''", "lora_local": "TEXT DEFAULT ''",
                   "lora_status": "VARCHAR(20) DEFAULT ''"},
    "speakers": {"gender": "VARCHAR(10) DEFAULT ''", "voices": "JSON"},
    "lines": {"emotion": "TEXT DEFAULT ''"},
    "locations": {"ambience": "TEXT DEFAULT ''", "ambience_asset_id": "INTEGER"},
    "episodes": {"music_plan": "JSON", "directed": "BOOLEAN DEFAULT FALSE"},
}


def _add_missing_columns() -> None:
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    with engine.begin() as conn:
        for table, cols in _NEW_COLUMNS.items():
            if not insp.has_table(table):
                continue
            have = {c["name"] for c in insp.get_columns(table)}
            for name, ddl in cols.items():
                if name not in have:
                    if_not = "IF NOT EXISTS " if engine.dialect.name == "postgresql" else ""
                    conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {if_not}"{name}" {ddl}'))
        if insp.has_table("projects"):  # the retired "Soft clean 3D" look (and no look) become the donghua look
            conn.execute(text("UPDATE projects SET look = 'donghua' WHERE look IS NULL OR look IN ('', 'soft3d')"))

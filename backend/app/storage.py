"""File storage. Everything lives under DATA_DIR and is served at /files/<path>.

Kept behind this small module so it can be swapped for S3/MinIO later.
"""
import shutil
import uuid
from pathlib import Path

from .config import get_settings


def root() -> Path:
    return get_settings().data_dir


def abs_path(rel: str) -> Path:
    p = (root() / rel).resolve()
    if root().resolve() not in p.parents and p != root().resolve():
        raise ValueError("path escapes data dir")
    return p


def new_path(folder: str, suffix: str, stem: str | None = None) -> tuple[str, Path]:
    """Return (relative path, absolute path) for a new file; folder is created."""
    stem = stem or uuid.uuid4().hex[:12]
    rel = f"{folder.strip('/')}/{stem}{suffix}"
    p = root() / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    return rel, p


def save_bytes(folder: str, suffix: str, data: bytes, stem: str | None = None) -> str:
    rel, p = new_path(folder, suffix, stem)
    p.write_bytes(data)
    return rel


def save_file(folder: str, src: Path, stem: str | None = None) -> str:
    rel, p = new_path(folder, src.suffix, stem)
    shutil.copyfile(src, p)
    return rel


def url(rel: str | None) -> str | None:
    return f"/files/{rel}" if rel else None

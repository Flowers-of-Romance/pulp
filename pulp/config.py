"""Configuration management for pulp."""
import os
from pathlib import Path


def get_root() -> Path:
    """Return the pulp root directory.

    Uses PULP_ROOT env var, falls back to current working directory.
    """
    root = os.environ.get("PULP_ROOT")
    if root:
        return Path(root)
    return Path.cwd()


def get_db_path() -> Path:
    return get_root() / "pulp.db"


def get_converted_dir() -> Path:
    d = get_root() / ".pulp" / "converted"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_highlighted_dir() -> Path:
    d = get_root() / ".pulp" / "highlighted"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_images_dir() -> Path:
    d = get_root() / ".pulp" / "images"
    d.mkdir(parents=True, exist_ok=True)
    return d


def resolve_filepath(path) -> Path:
    return get_root() / Path(path)

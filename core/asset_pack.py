"""Loads bundled resources (icon, font, theme, images) from the ``assets/`` folder."""
from __future__ import annotations

from pathlib import Path

from core.config import BASE_DIR

_ASSETS_DIR = (Path(BASE_DIR) / "assets").resolve()


def load_asset(name: str) -> bytes | None:
    """Return the bytes of ``assets/<name>`` (e.g. ``icon.png`` or ``font/font.ttf``), or None."""
    try:
        path = (_ASSETS_DIR / name).resolve()
        path.relative_to(_ASSETS_DIR)  # block path traversal
        return path.read_bytes()
    except (OSError, ValueError):
        return None

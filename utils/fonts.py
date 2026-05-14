"""
utils/fonts.py
──────────────
PIL font loader with LRU cache.

FIX (Design): reduced maxsize from 32 → 8 (only ~6 distinct call
signatures are used at runtime).  Exposes clear_font_cache() so
apply_settings() can flush stale entries after a DPI/size change.
"""

import os
import logging
from functools import lru_cache

logger = logging.getLogger("vlc_overlay")

# PIL is imported lazily so this module can be imported even when
# PIL_AVAILABLE is False (e.g. during startup before check_deps()).
try:
    from PIL import ImageFont as _ImageFont
    _PIL_OK = True
except ImportError:
    _PIL_OK = False


@lru_cache(maxsize=8)
def get_font(size_pt: int, bold: bool = False):
    """
    Return a PIL ImageFont for *size_pt* points.
    Falls back through Segoe UI → Arial → default bitmap font.
    Returns None when PIL is not available.
    """
    if not _PIL_OK:
        return None

    names = (
        ["segoeuib.ttf", "segoeui.ttf", "arial.ttf"]
        if bold
        else ["segoeui.ttf", "arial.ttf"]
    )
    search_dirs = [
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
        "/usr/share/fonts/truetype",
        "/System/Library/Fonts",
    ]

    for fname in names:
        for fdir in search_dirs:
            fp = os.path.join(fdir, fname)
            if os.path.exists(fp):
                try:
                    return _ImageFont.truetype(fp, size_pt)
                except Exception as exc:
                    logger.debug("Font load failed (%s): %s", fp, exc)

    # Final fallback — always available
    return _ImageFont.load_default()


def clear_font_cache() -> None:
    """Flush the LRU cache — call from apply_settings() after size changes."""
    get_font.cache_clear()
    logger.debug("Font cache cleared.")

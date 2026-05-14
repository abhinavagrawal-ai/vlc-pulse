"""
config.py
─────────
All configuration I/O, the thread-safe LiveCfg wrapper, app-wide constants,
and the Dark QSS theme string.

No Qt imports required here except for the QSS string (plain str).
"""

import json
import os
import threading
import logging

from utils.helpers import CONFIG_PATH

logger = logging.getLogger("vlc_overlay")

# ── App-wide constants ────────────────────────────────────────────────────────
APP_VERSION   = "8.1"
POLL_SEC      = 0.5          # VLC HTTP poll interval (seconds)
TICK_MS       = 50           # UI tick rate — 20 fps
FADE_MS       = 280          # QPropertyAnimation fade duration (ms)
FADE_DEBOUNCE = 0.30         # seconds to wait before fading back in
DEFAULT_SIZE  = 170          # default overlay diameter (px)
MIN_SIZE      = 110
MAX_SIZE      = 280
SS            = 2            # PIL supersampling factor

# Colour stops for the progress arc
_C0 = (0x1E, 0x90, 0xFF)    # blue  @ 0 %
_C1 = (0xFF, 0xBF, 0x00)    # amber @ 50 %
_C2 = (0x00, 0xE6, 0x64)    # green @ 100 %

# ── Config defaults ───────────────────────────────────────────────────────────
_CFG_DEFAULTS: dict = {
    "size":            DEFAULT_SIZE,
    "x":               -1,
    "y":               -1,
    "focus_mode":      False,
    "vlc_password":    "vlc",
    "port":            8080,
    "show_milestones": True,
}


def cfg_load() -> dict:
    """Load config from disk, merging with defaults for missing keys."""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            return {**_CFG_DEFAULTS, **json.load(fh)}
    except FileNotFoundError:
        return dict(_CFG_DEFAULTS)
    except Exception as exc:
        logger.warning("Config load failed (%s); using defaults.", exc)
        return dict(_CFG_DEFAULTS)


def cfg_save(data: dict) -> None:
    """Atomically write config to disk via a temp-file + os.replace."""
    tmp = CONFIG_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, CONFIG_PATH)
    except Exception as exc:
        logger.error("Config save failed: %s", exc)
        try:
            os.unlink(tmp)
        except OSError:
            pass


# ── Thread-safe live config (read by the poll thread) ────────────────────────
class _LiveCfg:
    """
    Caches password + port so the poll thread always sees the latest saved
    values without re-reading the file on every tick.

    FIX (Critical): removed the frozen module-level VLC_PASS constant.
    All code that needs the live password now reads LIVE_CFG.vlc_pass.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._reload()

    def _reload(self) -> None:
        c = cfg_load()
        with self._lock:
            self._pass = str(c.get("vlc_password", "vlc"))
            self._port = int(c.get("port", 8080))

    def reload(self) -> None:
        """Call after saving new settings so the poll thread picks them up."""
        self._reload()

    @property
    def vlc_pass(self) -> str:
        with self._lock:
            return self._pass

    @property
    def port(self) -> int:
        with self._lock:
            return self._port

    @property
    def vlc_url(self) -> str:
        # port property already acquires its own lock — no double-lock issue
        return f"http://localhost:{self.port}/requests/status.json"


LIVE_CFG = _LiveCfg()
logger.info("LIVE_CFG ready — port=%d", LIVE_CFG.port)


# ── Dark QSS theme ────────────────────────────────────────────────────────────
DARK_QSS = """
QWidget {
    background-color: #0c0c18;
    color: #e0e0e0;
    font-family: 'Segoe UI', Arial, sans-serif;
    font-size: 10px;
}
QDialog { background-color: #0c0c18; border: 1px solid #1e1e38; }
QLabel  { color: #e0e0e0; background: transparent; }
QLabel#title    { font-size: 14px; font-weight: bold; color: #ffffff; }
QLabel#subtitle { color: #888899; font-size: 9px; }
QLabel#ok  { color: #00e664; font-size: 9px; }
QLabel#err { color: #ff4455; font-size: 9px; }
QPushButton {
    background-color: #1a1a30; color: #aaaacc;
    border: 1px solid #2a2a44; border-radius: 4px;
    padding: 6px 16px; font-size: 10px;
}
QPushButton:hover   { background-color: #222240; color: #ffffff; border-color: #4f7bff; }
QPushButton:pressed { background-color: #111128; }
QPushButton#primary { background-color: #0a2a1a; color: #00e664;
                      border-color: #00e664; font-weight: bold; }
QPushButton#primary:hover { background-color: #0d3a22; }
QPushButton#danger  { background-color: #2a0a0a; color: #ff6666; border-color: #ff4455; }
QLineEdit {
    background-color: #111128; color: #e0e0e0;
    border: 1px solid #2a2a44; border-radius: 3px; padding: 4px 8px;
}
QLineEdit:focus { border-color: #4f7bff; }
QSlider::groove:horizontal { height: 4px; background: #1e1e38; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #4f7bff; border: 2px solid #7b9fff;
    width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
}
QSlider::sub-page:horizontal { background: #4f7bff; border-radius: 2px; }
QCheckBox { color: #ccccdd; spacing: 6px; }
QCheckBox::indicator {
    width: 14px; height: 14px;
    border: 1px solid #2a2a44; border-radius: 3px; background: #111128;
}
QCheckBox::indicator:checked { background: #4f7bff; border-color: #7b9fff; }
QTableWidget {
    background-color: #0e0e1e; gridline-color: #1e1e38;
    border: none; alternate-background-color: #111120;
}
QTableWidget::item          { padding: 4px 8px; color: #ccccdd; }
QTableWidget::item:selected { background-color: #1e3a88; color: #ffffff; }
QHeaderView::section {
    background-color: #131328; color: #7777ff;
    border: none; border-bottom: 1px solid #1e1e38;
    padding: 6px 8px; font-weight: bold; font-size: 9px;
}
QScrollBar:vertical          { background: #0c0c18; width: 8px; }
QScrollBar::handle:vertical  { background: #2a2a44; border-radius: 4px; min-height: 20px; }
QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical { height: 0; }
QMenu             { background-color: #111120; color: #e0e0e0; border: 1px solid #2a2a44; }
QMenu::item:selected { background-color: #4f7bff; color: #ffffff; }
QMenu::separator  { height: 1px; background: #2a2a44; margin: 3px 8px; }
"""

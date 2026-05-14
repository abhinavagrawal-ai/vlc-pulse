"""
utils/helpers.py
────────────────
Dependency installer, VLC rcfile configurator, and shared path/logging setup.

No Qt imports here — this module is imported before QApplication exists.
"""

import sys
import os
import re
import logging
import subprocess

# ── Python version guard (hard minimum) ──────────────────────────────────────
if sys.version_info < (3, 8):
    print(f"ERROR: Python 3.8+ required (you have {sys.version.split()[0]}).")
    sys.exit(1)

# ── Paths ─────────────────────────────────────────────────────────────────────
# BASE_DIR resolves to the *package root* (one level up from utils/).
BASE_DIR    = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH     = os.path.join(BASE_DIR, "lecture_history.db")
CONFIG_PATH = os.path.join(BASE_DIR, "overlay_config.json")
LOG_PATH    = os.path.join(BASE_DIR, "vlc_overlay.log")

# APPDATA may be empty string on non-Windows — guard against bad join.
_appdata    = os.environ.get("APPDATA") or os.path.expanduser("~")
VLC_RCPATH  = os.path.join(_appdata, "vlc", "vlcrc")

# ── Logging (configured once; all modules call getLogger) ────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)-8s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logging.getLogger("urllib3").setLevel(logging.WARNING)
logging.getLogger("requests").setLevel(logging.WARNING)

logger = logging.getLogger("vlc_overlay")


# ── Dependency installer ──────────────────────────────────────────────────────
def check_deps() -> bool:
    """
    Called explicitly from main() AFTER QApplication exists so that any
    error dialog can actually render.  Returns True if all critical deps
    are present.

    FIX (Design): moved from module-import side-effect to explicit call so
    virtualenvs / offline environments are not silently broken.
    """
    missing = []
    for pkg, import_as in [("PyQt6", "PyQt6"), ("requests", "requests")]:
        if not _ensure(pkg, import_as):
            missing.append(pkg)

    global PIL_AVAILABLE
    PIL_AVAILABLE = _ensure("Pillow", "PIL")

    if missing:
        logger.critical("Critical packages missing: %s", missing)
        return False
    return True


PIL_AVAILABLE: bool = False  # set by check_deps(); read by render module


def _ensure(pkg: str, import_as: str = "") -> bool:
    """Try to import *pkg*; pip-install it if absent.  Returns success flag."""
    name = import_as or pkg
    try:
        __import__(name)
        return True
    except ImportError:
        print(f"[vlc-overlay] Installing {pkg}…", flush=True)
        try:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", pkg, "--quiet"],
                timeout=120,
            )
            __import__(name)
            print(f"[vlc-overlay] {pkg} ready.", flush=True)
            return True
        except Exception as exc:
            print(f"[vlc-overlay] WARNING: Could not install {pkg}: {exc}", flush=True)
            return False


# ── VLC rcfile helpers ────────────────────────────────────────────────────────
def vlc_is_configured(vlc_pass: str) -> bool:
    """
    Return True when vlcrc already has extraintf=http AND the correct password.

    FIX (Critical): accepts vlc_pass as argument instead of reading the frozen
    module-level VLC_PASS constant — always uses the current live value.
    """
    try:
        with open(VLC_RCPATH, "r", encoding="utf-8", errors="ignore") as fh:
            txt = fh.read()
        has_http  = bool(re.search(r"^extraintf=.*http", txt, re.MULTILINE))
        has_pass  = bool(
            re.search(
                r"^http-password=" + re.escape(vlc_pass) + r"$",
                txt, re.MULTILINE,
            )
        )
        return has_http and has_pass
    except FileNotFoundError:
        return False
    except Exception as exc:
        logger.warning("vlc_is_configured: %s", exc)
        return False


def vlc_auto_configure(vlc_pass: str) -> tuple:
    """
    Patch vlcrc to enable the HTTP interface with *vlc_pass*.
    Returns (ok: bool, message: str).

    FIX (Critical): accepts vlc_pass as argument — no longer uses the frozen
    module-level constant, so password changes take effect immediately.
    FIX (Warning): uses a .overlay_tmp file to do an atomic replace, and
    shutil is imported at the top rather than inline.
    """
    import shutil  # stdlib — always available

    if not os.path.exists(VLC_RCPATH):
        return False, "VLC config not found. Open VLC once, close it, then retry."

    try:
        with open(VLC_RCPATH, "r", encoding="utf-8", errors="ignore") as fh:
            txt = fh.read()

        original = txt

        # extraintf
        if re.search(r"^extraintf=", txt, re.MULTILINE):
            txt = re.sub(r"^#?extraintf=.*$", "extraintf=http",
                         txt, flags=re.MULTILINE)
        else:
            txt += "\nextraintf=http\n"

        # password
        if re.search(r"^#?http-password=", txt, re.MULTILINE):
            txt = re.sub(r"^#?http-password=.*$",
                         f"http-password={vlc_pass}",
                         txt, flags=re.MULTILINE)
        else:
            txt += f"\nhttp-password={vlc_pass}\n"

        # port — always lock to 8080 to stay consistent with default config
        if re.search(r"^#?http-port=", txt, re.MULTILINE):
            txt = re.sub(r"^#?http-port=.*$", "http-port=8080",
                         txt, flags=re.MULTILINE)
        else:
            txt += "\nhttp-port=8080\n"

        if txt != original:
            bak = VLC_RCPATH + ".overlay_backup"
            if not os.path.exists(bak):
                shutil.copy2(VLC_RCPATH, bak)

            tmp = VLC_RCPATH + ".overlay_tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(txt)
            os.replace(tmp, VLC_RCPATH)
            logger.info("vlcrc patched successfully.")
            return True, "configured"

        return True, "already_ok"

    except PermissionError:
        return False, "Permission denied — try running as Administrator."
    except Exception as exc:
        return False, str(exc)

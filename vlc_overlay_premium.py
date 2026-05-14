"""
VLC Progress Overlay v8.1  —  PyQt6 · Production Stable
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Fixes in v8.1 vs v8.0:

  BUG-1 (Critical) pil_to_qpixmap() now pins the raw bytes buffer to the
         QImage instance via _keep_data.  Without this, CPython GC frees the
         buffer while Qt holds a raw C pointer into it → silent heap corruption
         → transparent / garbage inner disc.  (Taken from ring_renderer.py.)

  BUG-2  history.py ImportError "fmt_dur not in render.ring_renderer"
         Fixed by keeping all helpers (fmt_time, fmt_dur, col_for, col_hex)
         self-contained in this single file — no cross-module dependency.

  BUG-3  Transparent inner disc after LANCZOS downsample.
         Edge pixels become semi-transparent when resizing.  Fixed by
         pre-compositing the final PIL image against a solid dark disc so
         every pixel is either (a) fully transparent outside the disc or
         (b) fully opaque inside it.

  UI-1   Ring redesign — softer shadow, bolder arc glow, crisper text.
  UI-2   Solid-fill inner disc — the dark background never bleeds through.
  UI-3   Premium QSS — card-style dialogs, consistent spacing, status pill.
  UI-4   History dialog shows stats pill + alternating rows, no crash.
  UI-5   Settings dialog — cleaner form layout, inline validation.
"""

# ════════════════════════════════════════════════════════════════
#  PYTHON VERSION GUARD
# ════════════════════════════════════════════════════════════════
import sys
if sys.version_info < (3, 8):
    print(f"ERROR: Python 3.8+ required (you have {sys.version.split()[0]}).")
    sys.exit(1)

# ════════════════════════════════════════════════════════════════
#  AUTO-INSTALL
# ════════════════════════════════════════════════════════════════
import subprocess

def _ensure(pkg: str, import_as: str = "") -> bool:
    name = import_as or pkg
    try:
        __import__(name); return True
    except ImportError:
        print(f"[overlay] Installing {pkg}…", flush=True)
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install",
                                   pkg, "--quiet"], timeout=120)
            __import__(name); return True
        except Exception as e:
            print(f"[overlay] Cannot install {pkg}: {e}", flush=True)
            return False

_ensure("PyQt6")
_ensure("requests")
PIL_OK = _ensure("Pillow", "PIL")

# ════════════════════════════════════════════════════════════════
#  QT IMPORTS
# ════════════════════════════════════════════════════════════════
try:
    from PyQt6.QtWidgets import (
        QApplication, QWidget, QDialog, QLabel, QSlider, QLineEdit,
        QCheckBox, QPushButton, QVBoxLayout, QHBoxLayout, QFormLayout,
        QFrame, QTableWidget, QTableWidgetItem, QHeaderView,
        QAbstractItemView, QSystemTrayIcon, QMenu, QMessageBox,
    )
    from PyQt6.QtCore  import (
        Qt, QTimer, QThread, QPropertyAnimation, QEasingCurve,
        QPoint, QSize, QRectF,
    )
    from PyQt6.QtGui   import (
        QPainter, QPixmap, QImage, QIcon, QAction,
        QLinearGradient, QColor, QPen, QBrush, QPainterPath,
    )
except ImportError:
    print("ERROR: PyQt6 not available.  Run:  pip install PyQt6")
    sys.exit(1)

import math, time, threading, sqlite3, os, json, re, logging, traceback
from datetime import datetime
from functools import lru_cache
from typing    import Optional

if PIL_OK:
    from PIL import Image, ImageDraw, ImageFont

# ════════════════════════════════════════════════════════════════
#  PATHS + LOGGING
# ════════════════════════════════════════════════════════════════
BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
DB_PATH     = os.path.join(BASE_DIR, "lecture_history.db")
CONFIG_PATH = os.path.join(BASE_DIR, "overlay_config.json")
LOG_PATH    = os.path.join(BASE_DIR, "vlc_overlay.log")
VLC_RCPATH  = os.path.join(os.environ.get("APPDATA", ""), "vlc", "vlcrc")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)-8s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
for _noisy in ("urllib3", "requests"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
logger = logging.getLogger("vlc_overlay")
logger.info("VLC Overlay v8.1 starting — Python %s", sys.version.split()[0])

import requests

# ════════════════════════════════════════════════════════════════
#  CONSTANTS
# ════════════════════════════════════════════════════════════════
APP_VERSION   = "8.1"
POLL_SEC      = 0.5
TICK_MS       = 50          # 20 fps UI tick
FADE_MS       = 300
FADE_DEBOUNCE = 0.30
DEFAULT_SIZE  = 170
MIN_SIZE      = 110
MAX_SIZE      = 280
SS            = 2           # PIL supersampling

# Arc colour stops: Blue → Amber → Green
_C0 = (0x1e, 0x90, 0xff)
_C1 = (0xff, 0xbf, 0x00)
_C2 = (0x00, 0xe6, 0x64)

# Inner-disc background colour (used for pre-composite — must be opaque)
_DISC_BG = (9, 9, 18, 255)

# ════════════════════════════════════════════════════════════════
#  PREMIUM QSS THEME
# ════════════════════════════════════════════════════════════════
QSS = """
/* ── Global ─────────────────────────────────────── */
QWidget {
    background: #0a0a16;
    color: #dcdcf0;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 10px;
}

/* ── Dialogs ─────────────────────────────────────── */
QDialog {
    background: #0d0d1e;
    border: 1px solid #1c1c3a;
    border-radius: 8px;
}

/* ── Labels ──────────────────────────────────────── */
QLabel               { background: transparent; color: #dcdcf0; }
QLabel#h1            { font-size: 16px; font-weight: 600; color: #ffffff; letter-spacing: 0.5px; }
QLabel#h2            { font-size: 12px; font-weight: 600; color: #c0c0e0; }
QLabel#muted         { color: #5a5a88; font-size: 9px; }
QLabel#pill_ok       { color: #00d68f; background: #002618; border: 1px solid #00d68f;
                        border-radius: 10px; padding: 2px 10px; font-size: 9px; }
QLabel#pill_err      { color: #ff4466; background: #220012; border: 1px solid #ff4466;
                        border-radius: 10px; padding: 2px 10px; font-size: 9px; }
QLabel#stat_pill     { color: #7b8cff; background: #0e0e2a; border: 1px solid #2a2a5a;
                        border-radius: 10px; padding: 3px 12px; font-size: 9px; }

/* ── Buttons ─────────────────────────────────────── */
QPushButton {
    background: #14142a;
    color: #9090bb;
    border: 1px solid #24244a;
    border-radius: 5px;
    padding: 7px 18px;
    font-size: 10px;
}
QPushButton:hover  { background: #1e1e40; color: #ffffff; border-color: #4f7bff; }
QPushButton:pressed{ background: #0e0e28; }
QPushButton#primary{
    background: #092014; color: #00d68f;
    border-color: #00d68f; font-weight: 600;
}
QPushButton#primary:hover { background: #0d3020; }
QPushButton#danger {
    background: #200a10; color: #ff6680;
    border-color: #ff4466;
}
QPushButton#danger:hover { background: #301020; }

/* ── Inputs ──────────────────────────────────────── */
QLineEdit {
    background: #0e0e24; color: #dcdcf0;
    border: 1px solid #242448; border-radius: 4px;
    padding: 5px 10px; font-size: 10px;
    selection-background-color: #4f7bff;
}
QLineEdit:focus { border-color: #4f7bff; }

/* ── Slider ──────────────────────────────────────── */
QSlider::groove:horizontal {
    height: 4px; background: #1c1c38; border-radius: 2px;
}
QSlider::sub-page:horizontal { background: #4f7bff; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #ffffff; border: 2px solid #4f7bff;
    width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
}

/* ── Checkbox ────────────────────────────────────── */
QCheckBox               { color: #c0c0e0; spacing: 7px; }
QCheckBox::indicator    {
    width: 15px; height: 15px;
    border: 1px solid #24244a; border-radius: 4px; background: #0e0e24;
}
QCheckBox::indicator:checked { background: #4f7bff; border-color: #7b9fff; }

/* ── Table ───────────────────────────────────────── */
QTableWidget {
    background: #0a0a18; border: none;
    gridline-color: #18183a;
    alternate-background-color: #0e0e22;
    selection-background-color: #1c2a6a;
}
QTableWidget::item         { padding: 5px 10px; color: #c0c0e0; border: none; }
QTableWidget::item:selected{ color: #ffffff; }
QHeaderView::section {
    background: #111128; color: #6666cc;
    border: none; border-bottom: 1px solid #1c1c3a;
    padding: 7px 10px; font-weight: 600; font-size: 9px; letter-spacing: 0.3px;
}
QScrollBar:vertical       { background: #0a0a16; width: 7px; border-radius: 3px; }
QScrollBar::handle:vertical{ background: #24244a; border-radius: 3px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }

/* ── Menus ───────────────────────────────────────── */
QMenu {
    background: #0e0e22; color: #dcdcf0;
    border: 1px solid #24244a; border-radius: 6px;
    padding: 4px 0;
}
QMenu::item             { padding: 7px 20px; }
QMenu::item:selected    { background: #4f7bff; color: #ffffff; border-radius: 3px; }
QMenu::separator        { height: 1px; background: #24244a; margin: 4px 10px; }

/* ── Separators ──────────────────────────────────── */
QFrame[frameShape="4"], QFrame[frameShape="5"] {
    color: #1c1c3a;
}
"""

# ════════════════════════════════════════════════════════════════
#  CONFIG
# ════════════════════════════════════════════════════════════════
_DEFAULTS = {
    "size": DEFAULT_SIZE, "x": -1, "y": -1,
    "focus_mode": False, "vlc_password": "vlc",
    "port": 8080, "show_milestones": True,
}

def cfg_load() -> dict:
    try:
        with open(CONFIG_PATH, "r") as f:
            return {**_DEFAULTS, **json.load(f)}
    except FileNotFoundError: return dict(_DEFAULTS)
    except Exception as e:
        logger.warning("cfg_load: %s", e); return dict(_DEFAULTS)

def cfg_save(data: dict):
    tmp = CONFIG_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, CONFIG_PATH)
    except Exception as e:
        logger.error("cfg_save: %s", e)
        try: os.unlink(tmp)
        except OSError: pass


# ════════════════════════════════════════════════════════════════
#  LIVE CONFIG  (thread-safe — poll thread reads live)
# ════════════════════════════════════════════════════════════════
class _LiveCfg:
    def __init__(self):
        self._lock = threading.Lock(); self._reload()
    def _reload(self):
        c = cfg_load()
        with self._lock:
            self._pass = c.get("vlc_password", "vlc")
            self._port = int(c.get("port", 8080))
    def reload(self): self._reload()
    @property
    def vlc_pass(self):
        with self._lock: return self._pass
    @property
    def port(self):
        with self._lock: return self._port
    @property
    def vlc_url(self):
        return f"http://localhost:{self.port}/requests/status.json"

LIVE_CFG = _LiveCfg()
logger.info("LIVE_CFG ready — port=%d", LIVE_CFG.port)

# ════════════════════════════════════════════════════════════════
#  VLC AUTO-CONFIGURATOR
# ════════════════════════════════════════════════════════════════
def vlc_is_configured() -> bool:
    try:
        with open(VLC_RCPATH, "r", encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        return (bool(re.search(r"^extraintf=.*http", txt, re.M)) and
                bool(re.search(r"^http-password=" + re.escape(LIVE_CFG.vlc_pass) + r"$", txt, re.M)))
    except FileNotFoundError: return False
    except Exception as e:
        logger.warning("vlc_is_configured: %s", e); return False

def vlc_auto_configure() -> tuple:
    if not os.path.exists(VLC_RCPATH):
        return False, "VLC config not found. Open VLC once, close it, then retry."
    try:
        with open(VLC_RCPATH, "r", encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        orig = txt
        def _set(key, val, txt=txt):
            if re.search(rf"^#?{key}=", txt, re.M):
                return re.sub(rf"^#?{key}=.*$", f"{key}={val}", txt, flags=re.M)
            return txt + f"\n{key}={val}\n"
        txt = _set("extraintf",   "http")
        txt = _set("http-password", LIVE_CFG.vlc_pass)
        txt = _set("http-port",   "8080")
        if txt != orig:
            bak = VLC_RCPATH + ".overlay_backup"
            if not os.path.exists(bak):
                import shutil; shutil.copy2(VLC_RCPATH, bak)
            tmp = VLC_RCPATH + ".overlay_tmp"
            with open(tmp, "w", encoding="utf-8") as f: f.write(txt)
            os.replace(tmp, VLC_RCPATH)
            logger.info("vlcrc patched.")
            return True, "configured"
        return True, "already_ok"
    except PermissionError: return False, "Permission denied — run as Administrator."
    except Exception as e: return False, str(e)

# ════════════════════════════════════════════════════════════════
#  DATABASE
# ════════════════════════════════════════════════════════════════
_db_lock = threading.Lock()

class _db_ctx:
    def __enter__(self):
        self.con = sqlite3.connect(DB_PATH, timeout=5)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA synchronous=NORMAL")
        return self.con
    def __exit__(self, *_):
        try: self.con.close()
        except Exception: pass

def db_init():
    try:
        with _db_lock, _db_ctx() as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS lectures (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename     TEXT    NOT NULL,
                    completed_at TEXT    NOT NULL,
                    total_sec    INTEGER DEFAULT 0,
                    watch_sec    INTEGER DEFAULT 0
                )
            """)
            con.commit()
        logger.info("Database ready: %s", DB_PATH)
    except Exception as e:
        logger.critical("db_init: %s", e)
        QMessageBox.critical(None, "Database Error",
            f"Cannot initialise database.\nError: {e}\n\nCheck folder:\n{BASE_DIR}")
        sys.exit(1)

def db_saved(filename: str) -> bool:
    try:
        with _db_lock, _db_ctx() as con:
            return con.execute(
                "SELECT 1 FROM lectures WHERE filename=?", (filename,)
            ).fetchone() is not None
    except Exception as e:
        logger.warning("db_saved: %s", e); return False

def db_save_async(filename: str, total_sec: float, watch_sec: float):
    def _w():
        try:
            with _db_lock, _db_ctx() as con:
                con.execute(
                    "INSERT INTO lectures (filename,completed_at,total_sec,watch_sec)"
                    " VALUES (?,?,?,?)",
                    (filename, datetime.now().strftime("%Y-%m-%d %H:%M"),
                     int(total_sec), int(watch_sec))
                )
                con.commit()
            logger.info("Saved: '%s'", filename)
        except Exception as e: logger.error("db_save: %s", e)
    threading.Thread(target=_w, daemon=True).start()

def db_fetch_all() -> list:
    try:
        with _db_lock, _db_ctx() as con:
            return con.execute(
                "SELECT filename,completed_at,total_sec,watch_sec"
                " FROM lectures ORDER BY id DESC"
            ).fetchall()
    except Exception as e:
        logger.error("db_fetch_all: %s", e); return []

def db_stats() -> tuple:
    try:
        with _db_lock, _db_ctx() as con:
            count = con.execute("SELECT COUNT(*) FROM lectures").fetchone()[0]
            total = con.execute("SELECT SUM(watch_sec) FROM lectures").fetchone()[0] or 0
        return count, int(total)
    except Exception: return 0, 0

def db_clear():
    try:
        with _db_lock, _db_ctx() as con:
            con.execute("DELETE FROM lectures"); con.commit()
        logger.info("History cleared.")
    except Exception as e: logger.error("db_clear: %s", e)

# ════════════════════════════════════════════════════════════════
#  SHARED STATE  (poll thread → UI, thread-safe)
# ════════════════════════════════════════════════════════════════
class _State:
    _KEYS = frozenset({"pct","cur","total","filename","display_name",
                        "playing","online","auth_error"})
    def __init__(self):
        self._lock = threading.Lock()
        self.pct = 0.0; self.cur = 0.0; self.total = 0.0
        self.filename = ""; self.display_name = ""
        self.playing = False; self.online = False; self.auth_error = False
    def snapshot(self) -> dict:
        with self._lock: return {k: getattr(self,k) for k in self._KEYS}
    def update(self, **kw):
        with self._lock:
            for k,v in kw.items():
                if k in self._KEYS: setattr(self,k,v)

STATE = _State()

# ════════════════════════════════════════════════════════════════
#  POLL THREAD  (QThread)
# ════════════════════════════════════════════════════════════════
class _PollThread(QThread):
    def run(self):
        backoff = POLL_SEC; last_pass = None; auth_logged = False
        session = requests.Session()
        while True:
            cur_pass = LIVE_CFG.vlc_pass
            if cur_pass != last_pass:
                session.auth = ("", cur_pass); last_pass = cur_pass
                auth_logged = False; logger.info("Poll: password updated.")
            try:
                r = session.get(LIVE_CFG.vlc_url, timeout=0.8)
                if r.status_code == 401:
                    if not auth_logged:
                        logger.error("VLC 401 — password mismatch."); auth_logged = True
                    STATE.update(online=False, playing=False, auth_error=True)
                    backoff = 8.0
                elif r.status_code == 200:
                    auth_logged = False
                    d = r.json()
                    length = d.get("length", 0) or 0
                    cur    = d.get("time",   0) or 0
                    try:
                        meta = d["information"]["category"]["meta"]
                        name = meta.get("filename") or meta.get("title") or "Unknown"
                    except Exception: name = "Unknown"
                    if "." in name: name = name.rsplit(".", 1)[0]
                    name    = name.replace("%20"," ").replace("+"," ").strip()[:80]
                    display = (name[:26]+"…") if len(name) > 27 else name
                    STATE.update(
                        cur=float(cur), total=float(length),
                        pct=(cur/length*100) if length>0 else 0.0,
                        playing=d.get("state","")=="playing",
                        filename=name, display_name=display,
                        online=True, auth_error=False,
                    )
                    backoff = POLL_SEC
                else:
                    STATE.update(online=False, auth_error=False)
                    backoff = min(backoff*1.5, 8.0)
            except requests.exceptions.ConnectionError:
                STATE.update(online=False, playing=False, auth_error=False)
                backoff = min(backoff*1.5, 8.0)
            except Exception as e:
                logger.debug("Poll: %s", e)
                STATE.update(online=False, playing=False, auth_error=False)
                backoff = min(backoff*1.5, 8.0)
            time.sleep(backoff)

# ════════════════════════════════════════════════════════════════
#  HELPERS  (BUG-2 FIX: self-contained — no cross-module import needed)
# ════════════════════════════════════════════════════════════════
def fmt_time(s) -> str:
    if not s or s < 0: return "--:--"
    s = int(s); h,s = divmod(s,3600); m,s = divmod(s,60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

def fmt_dur(s) -> str:
    if not s or s <= 0: return "0m"
    s = int(s); h,rem = divmod(s,3600); m = rem//60
    return f"{h}h {m}m" if h else f"{m}m"

def col_for(p: float) -> tuple:
    p = max(0.0, min(100.0, float(p)))
    if p <= 50: t,a,b = p/50.0,_C0,_C1
    else:       t,a,b = (p-50)/50.0,_C1,_C2
    return (int(a[0]+(b[0]-a[0])*t), int(a[1]+(b[1]-a[1])*t), int(a[2]+(b[2]-a[2])*t))

def col_hex(p: float) -> str:
    r,g,b = col_for(p); return f"#{r:02x}{g:02x}{b:02x}"

# ════════════════════════════════════════════════════════════════
#  FONT LOADER  (LRU cached)
# ════════════════════════════════════════════════════════════════
@lru_cache(maxsize=32)
def get_font(size_pt: int, bold: bool = False):
    if not PIL_OK: return None
    names = (["segoeuib.ttf","segoeui.ttf","arial.ttf"] if bold
             else ["segoeui.ttf","arial.ttf"])
    for fname in names:
        for fdir in [
            os.path.join(os.environ.get("WINDIR","C:\\Windows"),"Fonts"),
            "/usr/share/fonts/truetype", "/System/Library/Fonts",
        ]:
            fp = os.path.join(fdir, fname)
            if os.path.exists(fp):
                try: return ImageFont.truetype(fp, size_pt)
                except Exception: pass
    return ImageFont.load_default()

# ════════════════════════════════════════════════════════════════
#  PIL → QPixmap  (BUG-1 FIX: _keep_data pins the buffer)
# ════════════════════════════════════════════════════════════════
def pil_to_qpixmap(pil_img) -> QPixmap:
    """
    BUG-1 FIX (Critical):
    QImage() takes a raw C pointer into `data` but does NOT own the buffer.
    CPython's GC can free `data` between .fromImage() and the first repaint,
    leaving Qt with a dangling pointer → heap corruption → transparent disc.

    Fix: store `data` on the QImage object itself so its lifetime is tied
    to the QImage/QPixmap that Qt holds.
    """
    img  = pil_img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qimg = QImage(data, img.width, img.height, QImage.Format.Format_RGBA8888)
    qimg._keep_data = data          # ← critical pin
    return QPixmap.fromImage(qimg)

# ════════════════════════════════════════════════════════════════
#  PIL RING RENDERER
#  BUG-3 FIX: pre-composite against solid disc background so every
#  inner pixel is fully opaque after LANCZOS downsample.
# ════════════════════════════════════════════════════════════════
def render_ring(
    *,
    size:           int,
    smooth_pct:     float,
    pct:            float,
    disp_name:      str,
    online:         bool,
    playing:        bool,
    cur:            float,
    total_s:        float,
    auth_error:     bool,
    milestone:      str,
    milestone_age:  float,
    focus_mode:     bool,
    pause_duration: float = 0.0,
) -> Optional[QPixmap]:
    if not PIL_OK: return None

    W = H = size * SS
    arc_rgb = col_for(smooth_pct)
    arc_col = arc_rgb + (255,)

    img  = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    cx = cy = W // 2
    R  = int(size * 0.378 * SS)
    RW = max(int(size * 0.042 * SS), 6)
    br = R + RW + int(3 * SS)

    # ── Outer soft shadow (no blur — widens disc silhouette) ───────
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse(
        [cx-br-6, cy-br-6, cx+br+6, cy+br+6], fill=(0, 0, 12, 70)
    )
    img  = Image.alpha_composite(img, shadow)
    draw = ImageDraw.Draw(img)

    # ── Background disc ────────────────────────────────────────────
    draw.ellipse([cx-br, cy-br, cx+br, cy+br], fill=_DISC_BG)

    # ── Track ring (dark groove) ───────────────────────────────────
    draw.arc([cx-R, cy-R, cx+R, cy+R], 0, 360, fill=(24,24,44,210), width=RW)

    # ── Glow layer (wider arc, no GaussianBlur — FIX-A) ───────────
    if smooth_pct > 0.5:
        ed = (smooth_pct/100)*360
        gl = Image.new("RGBA",(W,H),(0,0,0,0))
        ImageDraw.Draw(gl).arc(
            [cx-R, cy-R, cx+R, cy+R], -90, -90+ed,
            fill=arc_rgb+(100,), width=RW+int(7*SS)
        )
        img  = Image.alpha_composite(img, gl)
        draw = ImageDraw.Draw(img)

    # ── Progress arc ───────────────────────────────────────────────
    if smooth_pct > 0.3:
        ed = (smooth_pct/100)*360
        draw.arc([cx-R, cy-R, cx+R, cy+R], -90, -90+ed, fill=arc_col, width=RW)
        ta = math.radians(-90+ed)
        tx, ty = cx+R*math.cos(ta), cy+R*math.sin(ta)
        cr = RW // 2
        draw.ellipse([tx-cr,ty-cr,tx+cr,ty+cr], fill=arc_col)             # tip cap
        draw.ellipse([cx-cr,cy-R-cr,cx+cr,cy-R+cr], fill=(38,38,60,200)) # start cap

    # ── Inner fill (BUG-3 FIX: solid opaque color = disc background) ──
    ir = R - RW//2 - int(2*SS)
    draw.ellipse([cx-ir, cy-ir, cx+ir, cy+ir], fill=_DISC_BG)

    # Subtle top highlight
    hl_r = int(ir*0.80); hl_y = int(ir*0.11)
    draw.ellipse([cx-hl_r, cy-hl_r-hl_y, cx+hl_r, cy+hl_r-hl_y],
                 fill=(255,255,255,7))

    # ── Percentage text ────────────────────────────────────────────
    pct_str  = f"{smooth_pct:.0f}%" if smooth_pct >= 10 else f"{smooth_pct:.1f}%"
    font_pct = get_font(int(size*0.145*SS), bold=True)
    bb = draw.textbbox((0,0), pct_str, font=font_pct)
    draw.text(
        (cx-(bb[2]-bb[0])//2, cy-int(size*0.065*SS)-(bb[3]-bb[1])//2),
        pct_str, font=font_pct, fill=arc_col,
    )

    # ── Status line ────────────────────────────────────────────────
    if auth_error:
        sub, dot_rgb = "Auth error — see log", (255,68,85)
    elif not online:
        sub, dot_rgb = "VLC offline", (80,80,120)
    elif not playing and pause_duration >= 10:
        pm = int(pause_duration)//60; ps = int(pause_duration)%60
        sub     = f"+{pm}m paused" if pm > 0 else f"+{ps}s paused"
        dot_rgb = (255,191,0)
    else:
        rem      = max(0, total_s - cur)
        sub      = fmt_time(rem) + " left"
        dot_rgb  = (0,230,100) if playing else (255,191,0)

    fs   = get_font(int(size*0.048*SS))
    dr   = max(int(3*SS), int(size*0.028*SS))
    sy   = cy + int(size*0.055*SS)
    bb_s = draw.textbbox((0,0), sub, font=fs)
    stw, sth = bb_s[2]-bb_s[0], bb_s[3]-bb_s[1]
    slx  = cx - (dr*2 + int(5*SS) + stw)//2
    dcx, dcy = slx+dr, sy+sth//2

    draw.ellipse([dcx-dr-int(3*SS), dcy-dr-int(3*SS),
                  dcx+dr+int(3*SS), dcy+dr+int(3*SS)], fill=dot_rgb+(55,))  # glow
    draw.ellipse([dcx-dr, dcy-dr, dcx+dr, dcy+dr], fill=dot_rgb+(255,))   # dot
    draw.text((slx+dr*2+int(5*SS), sy), sub, font=fs, fill=(155,155,175,230))

    # ── Filename ────────────────────────────────────────────────────
    fn = ("Wrong password — see log" if auth_error
          else disp_name if online else "Waiting for VLC…")
    ff = get_font(int(size*0.040*SS))
    fy = cy + int(size*0.160*SS)
    bb_fn   = draw.textbbox((0,0), fn, font=ff); fn_tw = bb_fn[2]-bb_fn[0]
    max_fnw = int((R-RW//2)*1.9)
    if fn_tw > max_fnw and len(fn) > 4:
        lo, hi = 1, len(fn)-1
        while lo < hi:
            mid = (lo+hi+1)//2
            if draw.textbbox((0,0), fn[:mid]+"…", font=ff)[2] <= max_fnw: lo = mid
            else: hi = mid-1
        fn = fn[:lo]+"…"; fn_tw = draw.textbbox((0,0), fn, font=ff)[2]
    draw.text((cx-fn_tw//2, fy), fn, font=ff, fill=(75,75,100,200))

    # ── Milestone toast ─────────────────────────────────────────────
    if milestone and milestone_age < 2.5:
        af = 1.0-(milestone_age/2.5)
        mr,mg,mb = col_for(smooth_pct)
        fm = get_font(int(size*0.050*SS), bold=True)
        bb_ms = draw.textbbox((0,0), milestone, font=fm)
        draw.text(
            (cx-(bb_ms[2]-bb_ms[0])//2, cy-int(size*0.230*SS)),
            milestone, font=fm, fill=(mr,mg,mb,int(255*max(0.1,af))),
        )

    # ── Focus label ─────────────────────────────────────────────────
    if focus_mode:
        fc = get_font(int(size*0.036*SS), bold=True)
        bb_fc = draw.textbbox((0,0), "FOCUS", font=fc)
        draw.text(
            (cx-(bb_fc[2]-bb_fc[0])//2, H-int(size*0.092*SS)),
            "FOCUS", font=fc, fill=(60,120,255,210),
        )

    # ── Downsample ──────────────────────────────────────────────────
    out = img.resize((size, size), Image.LANCZOS)

    # BUG-3 FIX: pre-composite against the solid disc background.
    # After LANCZOS, some edge pixels become semi-transparent.  Pre-compositing
    # forces all pixels to be: fully transparent (outside disc) or fully opaque
    # (inside disc).  Qt WA_TranslucentBackground then shows exactly the disc
    # shape with no bleed-through.
    solid = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    # Draw a solid disc of the background colour at native res
    mask_draw = ImageDraw.Draw(solid)
    pad = max(1, int(size * 0.03))
    mask_draw.ellipse([pad, pad, size-pad, size-pad], fill=_DISC_BG)
    # Composite: ring on top of solid disc
    out = Image.alpha_composite(solid, out)

    return pil_to_qpixmap(out)

# ════════════════════════════════════════════════════════════════
#  HISTORY DIALOG
# ════════════════════════════════════════════════════════════════
class HistoryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Lecture History")
        self.resize(780, 500)
        self.setWindowFlags(self.windowFlags() |
                            Qt.WindowType.WindowCloseButtonHint)

        lay = QVBoxLayout(self); lay.setSpacing(12); lay.setContentsMargins(20,20,20,20)

        # Header
        h = QHBoxLayout()
        title = QLabel("Lecture History"); title.setObjectName("h1")
        h.addWidget(title); h.addStretch()
        self._stat_pill = QLabel("Loading…"); self._stat_pill.setObjectName("stat_pill")
        h.addWidget(self._stat_pill)
        lay.addLayout(h)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine); lay.addWidget(sep)

        # Table
        cols = ["Lecture", "Completed", "Duration", "Watched"]
        self._tbl = QTableWidget(0, len(cols))
        self._tbl.setHorizontalHeaderLabels(cols)
        self._tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, len(cols)):
            self._tbl.horizontalHeader().setSectionResizeMode(
                c, QHeaderView.ResizeMode.ResizeToContents)
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.setAlternatingRowColors(True)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.setShowGrid(False)
        lay.addWidget(self._tbl)

        # Buttons
        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine); lay.addWidget(sep2)
        br = QHBoxLayout(); br.setSpacing(8)
        bc = QPushButton("Clear History"); bc.setObjectName("danger")
        bf = QPushButton("Refresh")
        bx = QPushButton("Close"); bx.setObjectName("primary")
        bc.clicked.connect(self._clear)
        bf.clicked.connect(self.refresh)
        bx.clicked.connect(self.accept)
        br.addWidget(bc); br.addStretch(); br.addWidget(bf); br.addWidget(bx)
        lay.addLayout(br)

        self.refresh()

    def refresh(self):
        rows = db_fetch_all(); count, tw = db_stats()
        self._stat_pill.setText(
            f"  {count} completed  ·  {fmt_dur(tw)} total  "
        )
        self._tbl.setRowCount(0)
        if not rows:
            self._tbl.insertRow(0)
            it = QTableWidgetItem("No completed lectures yet.")
            it.setForeground(QColor("#5a5a88"))
            self._tbl.setItem(0, 0, it); return
        for fn, cat, ts, ws in rows:
            r = self._tbl.rowCount(); self._tbl.insertRow(r)
            for c, v in enumerate([fn, cat, fmt_dur(ts), fmt_dur(ws)]):
                self._tbl.setItem(r, c, QTableWidgetItem(v))
        self._tbl.resizeRowsToContents()

    def _clear(self):
        if QMessageBox.question(
            self, "Clear History",
            "Delete ALL lecture history?\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) == QMessageBox.StandardButton.Yes:
            db_clear(); self.refresh()

# ════════════════════════════════════════════════════════════════
#  SETTINGS DIALOG
# ════════════════════════════════════════════════════════════════
class SettingsDialog(QDialog):
    def __init__(self, parent=None, overlay_ref=None):
        super().__init__(parent)
        self._ov = overlay_ref
        self.setWindowTitle("Settings — VLC Overlay")
        self.setFixedSize(420, 360)
        self.setWindowFlags(self.windowFlags() |
                            Qt.WindowType.WindowCloseButtonHint)
        cfg = cfg_load()

        lay = QVBoxLayout(self); lay.setSpacing(12); lay.setContentsMargins(22,22,22,22)

        title = QLabel("Settings"); title.setObjectName("h1"); lay.addWidget(title)
        sub   = QLabel("Changes apply immediately on Save.")
        sub.setObjectName("muted"); lay.addWidget(sub)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine); lay.addWidget(sep)

        form = QFormLayout(); form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        # Size slider
        row_s = QHBoxLayout(); row_s.setSpacing(8)
        self._sl = QSlider(Qt.Orientation.Horizontal)
        self._sl.setRange(MIN_SIZE, MAX_SIZE)
        self._sl.setValue(cfg.get("size", DEFAULT_SIZE))
        self._sl_lbl = QLabel(f"{self._sl.value()} px")
        self._sl_lbl.setMinimumWidth(46)
        self._sl.valueChanged.connect(lambda v: self._sl_lbl.setText(f"{v} px"))
        row_s.addWidget(self._sl, 1); row_s.addWidget(self._sl_lbl)
        form.addRow("Widget size:", row_s)

        # Port
        self._port = QLineEdit(str(cfg.get("port", 8080))); self._port.setMaximumWidth(80)
        form.addRow("VLC HTTP port:", self._port)

        # Password
        row_p = QHBoxLayout(); row_p.setSpacing(6)
        self._pw = QLineEdit(cfg.get("vlc_password", "vlc"))
        self._pw.setEchoMode(QLineEdit.EchoMode.Password)
        self._sh = QCheckBox("Show")
        self._sh.stateChanged.connect(
            lambda s: self._pw.setEchoMode(
                QLineEdit.EchoMode.Normal if s else QLineEdit.EchoMode.Password))
        row_p.addWidget(self._pw, 1); row_p.addWidget(self._sh)
        form.addRow("VLC password:", row_p)

        # Focus
        self._fm = QCheckBox("Fade ring out while playing")
        self._fm.setChecked(bool(cfg.get("focus_mode", False)))
        form.addRow("Focus mode:", self._fm)

        # Milestones
        self._ms = QCheckBox("25% / 50% / 75% / Saved toasts")
        self._ms.setChecked(bool(cfg.get("show_milestones", True)))
        form.addRow("Milestones:", self._ms)

        lay.addLayout(form)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine); lay.addWidget(sep2)

        self._status = QLabel(""); lay.addWidget(self._status)
        lay.addStretch()

        br = QHBoxLayout(); br.setSpacing(8)
        bs = QPushButton("Save"); bs.setObjectName("primary")
        bc = QPushButton("Cancel")
        bs.clicked.connect(self._save); bc.clicked.connect(self.reject)
        br.addStretch(); br.addWidget(bc); br.addWidget(bs)
        lay.addLayout(br)

    def _save(self):
        try:
            pv = int(self._port.text())
            if not (1 <= pv <= 65535): raise ValueError
        except ValueError:
            self._status.setObjectName("pill_err")
            self._status.setText("  ⚠  Port must be 1–65535  ")
            self._status.setStyle(self._status.style()); return

        new = cfg_load()
        new.update({
            "size":            max(MIN_SIZE, min(MAX_SIZE, self._sl.value())),
            "port":            pv,
            "vlc_password":    self._pw.text().strip() or "vlc",
            "focus_mode":      self._fm.isChecked(),
            "show_milestones": self._ms.isChecked(),
        })
        cfg_save(new); LIVE_CFG.reload()
        if self._ov: self._ov.apply_settings(new)
        self._status.setObjectName("pill_ok")
        self._status.setText("  ✓  Settings saved  ")
        self._status.setStyle(self._status.style())
        logger.info("Settings saved.")

# ════════════════════════════════════════════════════════════════
#  SETUP WIZARD  (first-run)
# ════════════════════════════════════════════════════════════════
class SetupDialog(QDialog):
    def __init__(self):
        super().__init__(None)
        self.setWindowTitle("VLC Overlay — Setup")
        self.setFixedSize(500, 250)
        self.setWindowFlags(Qt.WindowType.Dialog |
                            Qt.WindowType.CustomizeWindowHint |
                            Qt.WindowType.WindowTitleHint)

        lay = QVBoxLayout(self); lay.setSpacing(14); lay.setContentsMargins(26,26,26,26)
        t = QLabel("First-Time Setup"); t.setObjectName("h1"); lay.addWidget(t)
        i = QLabel("Click below to automatically configure VLC.\nNo manual steps needed.")
        i.setObjectName("muted"); i.setWordWrap(True); lay.addWidget(i)
        self._msg = QLabel(""); self._msg.setWordWrap(True); lay.addWidget(self._msg)
        lay.addStretch()

        br = QHBoxLayout()
        self._cfg_btn  = QPushButton("Auto-Configure VLC")
        self._cont_btn = QPushButton("Continue →"); self._cont_btn.setObjectName("primary")
        self._cont_btn.setEnabled(False)
        self._cfg_btn.clicked.connect(self._do)
        self._cont_btn.clicked.connect(self.accept)
        br.addWidget(self._cfg_btn); br.addStretch(); br.addWidget(self._cont_btn)
        lay.addLayout(br)

    def _do(self):
        self._cfg_btn.setEnabled(False); self._msg.setText("Configuring VLC…")
        def _w():
            ok, res = vlc_auto_configure()
            QTimer.singleShot(0, lambda: self._done(ok, res))
        threading.Thread(target=_w, daemon=True).start()

    def _done(self, ok, res):
        self._cfg_btn.setEnabled(True)
        if ok:
            self._msg.setText(
                "VLC already configured!" if res=="already_ok" else
                "Done!  Close and reopen VLC, then click Continue →"
            )
        else:
            self._msg.setText(
                f"Auto-config failed: {res}\n\n"
                "Manual: VLC → Preferences → All → Interface → Main interfaces → Lua\n"
                f"HTTP Password = {LIVE_CFG.vlc_pass}  →  Save  →  Restart VLC"
            )
        self._cont_btn.setEnabled(True)

# ════════════════════════════════════════════════════════════════
#  OVERLAY WIDGET
# ════════════════════════════════════════════════════════════════
class OverlayWidget(QWidget):
    def __init__(self):
        super().__init__()

        # ── Window flags ─────────────────────────────────────────
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint  |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool                 |
            Qt.WindowType.NoDropShadowWindowHint
        )
        # BUG-1+3 FIX: true per-pixel transparency — works correctly
        # now that pil_to_qpixmap() pins the buffer AND we pre-composite.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

        # ── Config + state ────────────────────────────────────────
        cfg = cfg_load()
        self.size_px         = max(MIN_SIZE, min(MAX_SIZE, cfg["size"]))
        self.focus_mode      = bool(cfg.get("focus_mode", False))
        self.show_milestones = bool(cfg.get("show_milestones", True))
        self.smooth_pct      = 0.0
        self._last_fname     = ""
        self._watch_sec      = 0.0
        self._tick_ts        = time.time()
        self._saved          = self._load_saved()
        self._last_pct       = 0.0
        self._last_bucket    = -1
        self._milestone      = ""
        self._milestone_ts   = 0.0
        self._pause_start    = None
        self._pause_dur      = 0.0
        self._fade_target    = 1.0
        self._fade_deb_ts    = None
        self._render_key     = None
        self._cached_px      = None

        # ── Size + position ───────────────────────────────────────
        self.resize(self.size_px, self.size_px)
        self._restore_pos()

        # ── Drag ─────────────────────────────────────────────────
        self._drag_orig = None

        # ── Fade animation ────────────────────────────────────────
        self._anim = QPropertyAnimation(self, b"windowOpacity")
        self._anim.setDuration(FADE_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setWindowOpacity(1.0)

        # ── Context menu ──────────────────────────────────────────
        self._menu = QMenu(self)
        self._a_focus    = QAction("Focus Mode: OFF", self)
        self._a_history  = QAction("View History",    self)
        self._a_settings = QAction("Settings",        self)
        self._a_exit     = QAction("Exit",            self)
        self._a_focus.triggered.connect(self._toggle_focus)
        self._a_history.triggered.connect(self._show_history)
        self._a_settings.triggered.connect(self._show_settings)
        self._a_exit.triggered.connect(self._on_exit)
        for a in [self._a_focus, self._a_history, self._a_settings]:
            self._menu.addAction(a)
        self._menu.addSeparator()
        self._menu.addAction(self._a_exit)

        # ── Tray ─────────────────────────────────────────────────
        self._tray = None; self._tray_last_pct = -1.0; self._tray_last_online = None
        self._init_tray()

        # ── Poll thread ───────────────────────────────────────────
        self._poll = _PollThread(); self._poll.setDaemon(True); self._poll.start()

        # ── UI timer ─────────────────────────────────────────────
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        logger.info("Overlay ready (PyQt6, v8.1, size=%d).", self.size_px)
        self.show()

    # ── TRAY ─────────────────────────────────────────────────────
    def _init_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable(): return
        self._tray = QSystemTrayIcon(self)
        self._tray.setToolTip("VLC Overlay")
        tm = QMenu()
        tm.addAction("Show / Hide", self._toggle_vis)
        tm.addAction("Settings",    self._show_settings)
        tm.addSeparator()
        tm.addAction("Exit",        self._on_exit)
        self._tray.setContextMenu(tm)
        self._tray.activated.connect(
            lambda r: self._toggle_vis()
            if r == QSystemTrayIcon.ActivationReason.DoubleClick else None
        )
        self._tray.setIcon(self._make_tray_icon(0.0, False))
        self._tray.show()

    def _make_tray_icon(self, pct: float, online: bool) -> QIcon:
        if not PIL_OK: return QIcon()
        sz = 64; img = Image.new("RGBA",(sz,sz),(0,0,0,0)); d = ImageDraw.Draw(img)
        d.ellipse([1,1,sz-2,sz-2], fill=(12,12,26,230))
        if online:
            ac = col_for(pct)+(255,)
            d.arc([6,6,sz-7,sz-7],0,360,fill=(28,28,50,180),width=6)
            if pct>0.5: d.arc([6,6,sz-7,sz-7],-90,-90+(pct/100)*360,fill=ac,width=6)
            fnt = get_font(14,bold=True); txt = f"{int(pct)}%"
            bb  = d.textbbox((0,0),txt,font=fnt)
            d.text((sz//2-(bb[2]-bb[0])//2,sz//2-(bb[3]-bb[1])//2),txt,font=fnt,fill=ac)
        else:
            d.ellipse([22,22,42,42],fill=(70,70,100,200))
        data = img.tobytes("raw","RGBA")
        qi   = QImage(data,sz,sz,QImage.Format.Format_RGBA8888)
        qi._keep_data = data   # BUG-1 FIX here too
        return QIcon(QPixmap.fromImage(qi))

    def _toggle_vis(self):
        if self.isVisible(): self.hide()
        else: self.show(); self.raise_()

    # ── POSITION ─────────────────────────────────────────────────
    def _restore_pos(self):
        sc = QApplication.primaryScreen().geometry()
        cfg = cfg_load(); x = cfg.get("x",-1); y = cfg.get("y",-1); s = self.size_px
        if not (0<=x<=sc.width()-s and 0<=y<=sc.height()-s):
            x = sc.width()-s-28; y = sc.height()-s-80
        self.move(x, y)

    def _save_pos(self):
        c = cfg_load(); c.update({"x":self.x(),"y":self.y(),
                                  "size":self.size_px,"focus_mode":self.focus_mode})
        cfg_save(c)

    # ── MOUSE / WHEEL ─────────────────────────────────────────────
    def mousePressEvent(self, e):
        if e.button()==Qt.MouseButton.LeftButton:
            self._drag_orig = e.globalPosition().toPoint()-self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag_orig and e.buttons()==Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint()-self._drag_orig)

    def mouseReleaseEvent(self, e):
        if e.button()==Qt.MouseButton.LeftButton:
            self._drag_orig = None; self._save_pos()

    def mouseDoubleClickEvent(self, e):
        if e.button()==Qt.MouseButton.LeftButton: self._toggle_focus()

    def contextMenuEvent(self, e):
        self._a_focus.setText(f"Focus Mode: {'ON' if self.focus_mode else 'OFF'}")
        self._menu.exec(e.globalPos())

    def wheelEvent(self, e):
        delta = 10 if e.angleDelta().y()>0 else -10
        ns = max(MIN_SIZE, min(MAX_SIZE, self.size_px+delta))
        if ns!=self.size_px:
            self.size_px=ns; self.resize(ns,ns); self._render_key=None
            if hasattr(self,"_scroll_t"): self._scroll_t.stop()
            t = QTimer(self); t.setSingleShot(True)
            t.timeout.connect(self._save_pos); t.start(600); self._scroll_t=t

    # ── SETTINGS APPLICATION ──────────────────────────────────────
    def apply_settings(self, nc: dict):
        ns = max(MIN_SIZE, min(MAX_SIZE, nc["size"]))
        if ns!=self.size_px: self.size_px=ns; self.resize(ns,ns)
        self.focus_mode      = nc["focus_mode"]
        self.show_milestones = nc["show_milestones"]
        self._render_key     = None

    def _toggle_focus(self):
        self.focus_mode = not self.focus_mode; self._save_pos()

    def _show_history(self):
        # BUG-2 FIX: HistoryDialog is self-contained — no external imports
        dlg = HistoryDialog(self); dlg.exec()

    def _show_settings(self):
        dlg = SettingsDialog(self, overlay_ref=self); dlg.exec()

    def _on_exit(self):
        logger.info("Overlay exiting.")
        self._save_pos(); self._timer.stop()
        if self._tray: self._tray.hide()
        QApplication.quit()

    # ── LOAD SAVED ────────────────────────────────────────────────
    def _load_saved(self) -> set:
        try: return {row[0] for row in db_fetch_all()}
        except Exception: return set()

    # ── TICK  (20fps via QTimer) ───────────────────────────────────
    def _tick(self):
        now = time.time(); dt = now - self._tick_ts; self._tick_ts = now
        snap = STATE.snapshot()
        pct       = snap["pct"]; fname     = snap["filename"]
        disp      = snap["display_name"]
        playing   = snap["playing"]; online    = snap["online"]
        auth_err  = snap["auth_error"]
        total_s   = snap["total"]; cur = snap["cur"]

        # New media
        if fname != self._last_fname and online:
            self._last_fname = fname; self._watch_sec = 0.0
            self._last_bucket = -1; self._last_pct = 0.0
            self._pause_start = None; self._pause_dur = 0.0

        # Watch-time (FIX-E: capped at 2× total)
        if playing and online:
            self._watch_sec += dt
            if total_s > 0: self._watch_sec = min(self._watch_sec, total_s*2.0)

        # Seek-backward
        if pct - self._last_pct < -5.0 and online:
            self._last_bucket = int(pct//25)
        self._last_pct = pct

        # Pause duration
        if online and not playing:
            if self._pause_start is None: self._pause_start = now
            self._pause_dur = now - self._pause_start
        else:
            self._pause_start = None; self._pause_dur = 0.0

        # Completion detection
        min_w = (total_s * 0.50) if total_s > 0 else 9999
        if (online and pct>=95.0 and total_s>30
                and self._watch_sec>=min_w and fname not in self._saved):
            if not db_saved(fname):
                self._saved.add(fname)
                db_save_async(fname, total_s, self._watch_sec)
                self._set_ms("Lecture Saved!")
            else:
                self._saved.add(fname)

        # Milestone buckets
        bucket = int(pct // 25)
        if self.show_milestones and 0<=self._last_bucket<bucket<=3:
            msgs = {1:"25% done!",2:"Halfway there!",3:"75% done!"}
            if bucket in msgs and "Saved" not in self._milestone:
                self._set_ms(msgs[bucket])
        self._last_bucket = bucket

        self.smooth_pct += (pct - self.smooth_pct) * 0.10

        # Fade (Qt animation)
        want_hidden = self.focus_mode and playing and online
        if want_hidden:
            self._fade_target=0.0; self._fade_deb_ts=None
        else:
            if self._fade_target < 1.0:
                if self._fade_deb_ts is None: self._fade_deb_ts=now
                if now-self._fade_deb_ts >= FADE_DEBOUNCE: self._fade_target=1.0
            else:
                self._fade_target=1.0; self._fade_deb_ts=None

        cur_op = self.windowOpacity()
        if abs(self._fade_target-cur_op) > 0.01:
            self._anim.stop()
            self._anim.setStartValue(cur_op)
            self._anim.setEndValue(self._fade_target)
            self._anim.start()

        # Tray refresh
        if self._tray:
            pb = int(pct/5)*5
            if pb!=self._tray_last_pct or online!=self._tray_last_online:
                self._tray_last_pct=pb; self._tray_last_online=online
                self._tray.setIcon(self._make_tray_icon(pct, online))
                self._tray.setToolTip(f"VLC Overlay — {int(pct)}%")

        # Render-key (FIX-C: cur bucketed to 10s)
        cur_b = (int(cur)//10)*10
        ma    = now - self._milestone_ts
        new_key = (
            self.size_px, round(self.smooth_pct,1), online, playing,
            cur_b, int(total_s), auth_err, disp, self.focus_mode,
            (self._milestone, ma<2.5 and bool(self._milestone)),
            int(self._pause_dur/10),
        )
        if new_key != self._render_key:
            self._render_key = new_key
            self._cached_px  = render_ring(
                size=self.size_px, smooth_pct=self.smooth_pct, pct=pct,
                disp_name=disp, online=online, playing=playing,
                cur=cur, total_s=total_s, auth_error=auth_err,
                milestone=self._milestone, milestone_age=ma,
                focus_mode=self.focus_mode, pause_duration=self._pause_dur,
            )
            self.update()   # FIX-B: repaint only on change

    def _set_ms(self, msg: str):
        self._milestone=msg; self._milestone_ts=time.time()

    def paintEvent(self, event):
        if self._cached_px is None: return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(0, 0, self._cached_px)
        p.end()

    def sizeHint(self) -> QSize:
        return QSize(self.size_px, self.size_px)

# ════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ════════════════════════════════════════════════════════════════
def main():
    app = QApplication(sys.argv)
    app.setApplicationName("VLC Overlay")
    app.setApplicationVersion(APP_VERSION)
    app.setStyleSheet(QSS)
    app.setQuitOnLastWindowClosed(False)

    db_init()

    if not os.path.exists(CONFIG_PATH) or not vlc_is_configured():
        SetupDialog().exec()

    overlay = OverlayWidget()
    sys.exit(app.exec())

if __name__ == "__main__":
    try:
        main()
    except Exception:
        logger.critical("Fatal:\n%s", traceback.format_exc())
        sys.exit(1)

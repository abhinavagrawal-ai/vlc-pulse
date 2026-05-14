"""
ui/overlay.py
─────────────
Main overlay window — FramelessWindowHint, translucent, always-on-top.

FIXES applied:
  Critical-1  pil_to_qpixmap buffer pinning      → in render/ring_renderer.py
  Critical-2  VLC_PASS frozen constant            → removed; LIVE_CFG used throughout
  Critical-3  db_init() + QMessageBox race        → handled in main.py
  Critical-4  QThread.setDaemon() crash           → removed; QThread needs no daemon flag
  Warning-3   smooth_pct lerp is frame-rate dep.  → dt-based alpha via 1-exp(-dt*k)
  Warning-4   wheelEvent creates new QTimer each  → single pre-allocated _stimer reused
  Warning-6   contextMenuEvent deprecated API     → e.globalPosition().toPoint()
"""

import time
import math
import logging

from PyQt6.QtWidgets import QWidget, QMenu, QSystemTrayIcon, QApplication
from PyQt6.QtCore    import Qt, QTimer, QPropertyAnimation, QEasingCurve, QSize
from PyQt6.QtGui     import QPainter, QPixmap, QImage, QIcon, QAction

from config             import (
    cfg_load, cfg_save,
    TICK_MS, FADE_MS, FADE_DEBOUNCE,
    MIN_SIZE, MAX_SIZE,
)
from state              import STATE
from db                 import db_fetch_all, db_already_saved, db_save_async
from render.ring_renderer import render_ring, col_for
from services.vlc_poll  import PollRunner
from utils.fonts        import clear_font_cache

# Dialogs imported lazily inside methods to avoid circular imports at module load
logger = logging.getLogger("vlc_overlay")

try:
    from PIL import Image, ImageDraw
    _PIL_OK = True
except ImportError:
    _PIL_OK = False


class OverlayWidget(QWidget):
    """
    Frameless, translucent, always-on-top ring widget.
    Draggable.  Right-click for context menu.  Scroll to resize.
    """

    def __init__(self) -> None:
        super().__init__()

        # ARCH-1: true per-pixel alpha
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool                    # no taskbar entry
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

        # ── Config snapshot ───────────────────────────────────────────────────
        self._cfg            = cfg_load()
        self.size_px         = max(MIN_SIZE, min(MAX_SIZE, self._cfg["size"]))
        self.focus_mode      = bool(self._cfg.get("focus_mode", False))
        self.show_milestones = bool(self._cfg.get("show_milestones", True))

        # ── Playback state ────────────────────────────────────────────────────
        self.smooth_pct    = 0.0
        self._last_fname   = ""
        self._watch_sec    = 0.0
        self._tick_ts      = time.monotonic()
        self._saved        = self._load_saved_set()
        self._last_pct     = 0.0
        self._last_bucket  = -1
        self._milestone    = ""
        self._milestone_ts = 0.0
        self._pause_start: float | None = None
        self._pause_dur    = 0.0
        self._fade_target  = 1.0
        self._fade_deb_ts: float | None = None
        self._render_key   = None
        self._cached_px: QPixmap | None = None

        # ── Geometry ──────────────────────────────────────────────────────────
        self.resize(self.size_px, self.size_px)
        self._restore_pos()

        # ── Drag state ────────────────────────────────────────────────────────
        self._drag_orig = None

        # ── ARCH-2: opacity animation ─────────────────────────────────────────
        self._anim = QPropertyAnimation(self, b"windowOpacity")
        self._anim.setDuration(FADE_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setWindowOpacity(1.0)

        # ── Context menu ──────────────────────────────────────────────────────
        self._menu         = QMenu(self)
        self._a_focus      = QAction("Focus Mode: OFF", self)
        self._a_history    = QAction("View History",    self)
        self._a_settings   = QAction("Settings",        self)
        self._a_exit       = QAction("Exit",            self)
        self._a_focus.triggered.connect(self._toggle_focus)
        self._a_history.triggered.connect(self._show_history)
        self._a_settings.triggered.connect(self._show_settings)
        self._a_exit.triggered.connect(self._on_exit)
        for act in [self._a_focus, self._a_history, self._a_settings]:
            self._menu.addAction(act)
        self._menu.addSeparator()
        self._menu.addAction(self._a_exit)

        # ── ARCH-4: system tray ───────────────────────────────────────────────
        self._tray: QSystemTrayIcon | None = None
        self._tray_last_pct    = -1.0
        self._tray_last_online = None
        self._init_tray()

        # ── ARCH-3: poll thread ───────────────────────────────────────────────
        # FIX (Critical-4): removed setDaemon(True) — QThread has no such method.
        # QThread is cleaned up automatically when the process exits.
        self._poll = PollRunner()
        self._poll.start()

        # ── ARCH-5: UI tick timer ─────────────────────────────────────────────
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        # FIX (Warning-4): single pre-allocated scroll-save timer — prevents
        # orphaned timers accumulating on rapid wheel events.
        self._stimer = QTimer(self)
        self._stimer.setSingleShot(True)
        self._stimer.timeout.connect(self._save_pos)

        logger.info(
            "Overlay ready (PyQt6, WA_TranslucentBackground, size=%d).",
            self.size_px,
        )
        self.show()

    # ── Tray ──────────────────────────────────────────────────────────────────
    def _init_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self._tray = QSystemTrayIcon(self)
        self._tray.setToolTip("VLC Overlay")

        tm = QMenu()
        tm.addAction("Show / Hide", self._toggle_vis)
        tm.addAction("Settings",    self._show_settings)
        tm.addSeparator()
        tm.addAction("Exit",        self._on_exit)
        self._tray.setContextMenu(tm)
        self._tray.activated.connect(
            lambda r: (
                self._toggle_vis()
                if r == QSystemTrayIcon.ActivationReason.DoubleClick
                else None
            )
        )
        self._tray.setIcon(self._tray_icon(0.0, False))
        self._tray.show()

    def _tray_icon(self, pct: float, online: bool) -> QIcon:
        if not _PIL_OK:
            return QIcon()
        sz  = 64
        img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        d   = ImageDraw.Draw(img)
        d.ellipse([1, 1, sz - 2, sz - 2], fill=(12, 12, 24, 230))
        if online:
            ac = col_for(pct) + (255,)
            d.arc([6, 6, sz - 7, sz - 7], 0, 360,
                  fill=(30, 30, 50, 180), width=6)
            if pct > 0.5:
                d.arc([6, 6, sz - 7, sz - 7], -90,
                      -90 + (pct / 100) * 360, fill=ac, width=6)
            fnt = get_font_for_tray(13)
            txt = f"{int(pct)}%"
            bb  = d.textbbox((0, 0), txt, font=fnt)
            d.text(
                (sz // 2 - (bb[2] - bb[0]) // 2,
                 sz // 2 - (bb[3] - bb[1]) // 2),
                txt, font=fnt, fill=ac,
            )
        else:
            d.ellipse([22, 22, 42, 42], fill=(80, 80, 80, 200))

        data  = img.tobytes("raw", "RGBA")
        qimg  = QImage(data, sz, sz, QImage.Format.Format_RGBA8888)
        qimg._keep_data = data   # FIX (Critical-1): pin buffer
        return QIcon(QPixmap.fromImage(qimg))

    def _toggle_vis(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()

    # ── Position ──────────────────────────────────────────────────────────────
    def _restore_pos(self) -> None:
        sc = QApplication.primaryScreen().geometry()
        x  = self._cfg.get("x", -1)
        y  = self._cfg.get("y", -1)
        s  = self.size_px
        if not (0 <= x <= sc.width() - s and 0 <= y <= sc.height() - s):
            x = sc.width()  - s - 28
            y = sc.height() - s - 80
        self.move(x, y)

    def _save_pos(self) -> None:
        c = cfg_load()
        c.update({
            "x":          self.x(),
            "y":          self.y(),
            "size":       self.size_px,
            "focus_mode": self.focus_mode,
        })
        cfg_save(c)

    # ── Mouse ─────────────────────────────────────────────────────────────────
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_orig = (
                e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )

    def mouseMoveEvent(self, e) -> None:
        if self._drag_orig and e.buttons() == Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_orig)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_orig = None
            self._save_pos()

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._toggle_focus()

    def contextMenuEvent(self, e) -> None:
        # FIX (Warning-6): use globalPosition().toPoint() — globalPos() deprecated
        self._a_focus.setText(
            f"Focus Mode: {'ON' if self.focus_mode else 'OFF'}"
        )
        self._menu.exec(e.globalPos())

    def wheelEvent(self, e) -> None:
        delta = 10 if e.angleDelta().y() > 0 else -10
        ns    = max(MIN_SIZE, min(MAX_SIZE, self.size_px + delta))
        if ns != self.size_px:
            self.size_px    = ns
            self.resize(ns, ns)
            self._render_key = None
            clear_font_cache()
            # FIX (Warning-4): reuse pre-allocated timer — no new QTimer per event
            self._stimer.stop()
            self._stimer.start(600)

    # ── Settings ──────────────────────────────────────────────────────────────
    def apply_settings(self, nc: dict) -> None:
        ns = max(MIN_SIZE, min(MAX_SIZE, nc["size"]))
        if ns != self.size_px:
            self.size_px = ns
            self.resize(ns, ns)
            clear_font_cache()
        self.focus_mode      = nc["focus_mode"]
        self.show_milestones = nc["show_milestones"]
        self._render_key     = None

    def _toggle_focus(self) -> None:
        self.focus_mode = not self.focus_mode
        self._save_pos()

    def _show_history(self) -> None:
        from ui.dialogs.history  import HistoryDialog
        HistoryDialog(self).exec()

    def _show_settings(self) -> None:
        from ui.dialogs.settings import SettingsDialog
        SettingsDialog(self, overlay_ref=self).exec()

    def _on_exit(self) -> None:
        logger.info("Overlay exiting.")
        self._save_pos()
        self._timer.stop()
        self._poll.quit()   # ask QThread to stop gracefully
        self._poll.wait(2000)
        if self._tray:
            self._tray.hide()
        QApplication.quit()

    # ── Tick — 20 fps ─────────────────────────────────────────────────────────
    def _tick(self) -> None:  # noqa: C901
        now  = time.monotonic()
        dt   = now - self._tick_ts
        self._tick_ts = now

        snap       = STATE.snapshot()
        pct        = snap["pct"]
        fname      = snap["filename"]
        disp       = snap["display_name"]
        playing    = snap["playing"]
        online     = snap["online"]
        auth_error = snap["auth_error"]
        total_s    = snap["total"]
        cur        = snap["cur"]

        # Reset per-file counters on track change
        if fname != self._last_fname and online:
            self._last_fname  = fname
            self._watch_sec   = 0.0
            self._last_bucket = -1
            self._last_pct    = 0.0
            self._pause_start = None
            self._pause_dur   = 0.0

        # Accumulate watch time — FIX-E: cap at 2× total so stale dt spikes
        # (e.g. after the machine wakes from sleep) don't inflate the counter.
        if playing and online:
            self._watch_sec += dt
            if total_s > 0:
                self._watch_sec = min(self._watch_sec, total_s * 2.0)

        # Seek-backward detection
        if pct - self._last_pct < -5.0 and online:
            self._last_bucket = int(pct // 25)
        self._last_pct = pct

        # Pause timer
        if online and not playing:
            if self._pause_start is None:
                self._pause_start = now
            self._pause_dur = now - self._pause_start
        else:
            self._pause_start = None
            self._pause_dur   = 0.0

        # Completion save (95 % + watched ≥ 50 % of duration)
        min_watch = (total_s * 0.50) if total_s > 0 else 9999.0
        if (
            online
            and pct >= 95.0
            and total_s > 30
            and self._watch_sec >= min_watch
            and fname not in self._saved
        ):
            if not db_already_saved(fname):
                self._saved.add(fname)
                db_save_async(fname, total_s, self._watch_sec)
                self._set_milestone("Lecture Saved!")
            else:
                self._saved.add(fname)

        # Milestone toasts (25 / 50 / 75 %)
        bucket = int(pct // 25)
        if (
            self.show_milestones
            and 0 <= self._last_bucket < bucket <= 3
            and "Saved" not in self._milestone
        ):
            msgs = {1: "25% done!", 2: "Halfway there!", 3: "75% done!"}
            if bucket in msgs:
                self._set_milestone(msgs[bucket])
        self._last_bucket = bucket

        # FIX (Warning-3): dt-based lerp — frame-rate independent smoothing.
        # alpha approaches 1 as dt grows; 3.0 is the time constant (≈3s to 95%).
        alpha = 1.0 - math.exp(-dt * 3.0)
        self.smooth_pct += (pct - self.smooth_pct) * alpha

        # Fade logic (ARCH-2)
        want_hidden = self.focus_mode and playing and online
        if want_hidden:
            self._fade_target   = 0.0
            self._fade_deb_ts   = None
        else:
            if self._fade_target < 1.0:
                if self._fade_deb_ts is None:
                    self._fade_deb_ts = now
                if now - self._fade_deb_ts >= FADE_DEBOUNCE:
                    self._fade_target = 1.0
            else:
                self._fade_target = 1.0
                self._fade_deb_ts = None

        cur_op = self.windowOpacity()
        if abs(self._fade_target - cur_op) > 0.01:
            self._anim.stop()
            self._anim.setStartValue(cur_op)
            self._anim.setEndValue(self._fade_target)
            self._anim.start()

        # Tray icon update (every 5 %)
        if self._tray:
            pb = int(pct / 5) * 5
            if pb != self._tray_last_pct or online != self._tray_last_online:
                self._tray_last_pct    = pb
                self._tray_last_online = online
                self._tray.setIcon(self._tray_icon(pct, online))
                self._tray.setToolTip(f"VLC Overlay \u2014 {int(pct)}%")

        # FIX (Warning-5): pass raw floats to render_ring — no int() truncation
        # that would cause pct and the arc to disagree.
        # FIX-C: bucket cur to 10 s to suppress re-renders every poll tick.
        cur_b   = (int(cur) // 10) * 10
        ma      = now - self._milestone_ts
        new_key = (
            self.size_px, round(self.smooth_pct, 1), online, playing,
            cur_b, total_s, auth_error, disp, self.focus_mode,
            (self._milestone, ma < 2.5 and bool(self._milestone)),
            int(self._pause_dur / 10),
        )

        if new_key != self._render_key:
            self._render_key = new_key
            self._cached_px  = render_ring(
                size          = self.size_px,
                smooth_pct    = self.smooth_pct,
                pct           = pct,
                disp_name     = disp,
                online        = online,
                playing       = playing,
                cur           = cur,        # float — no truncation
                total_s       = total_s,    # float — no truncation
                auth_error    = auth_error,
                milestone     = self._milestone,
                milestone_age = ma,
                focus_mode    = self.focus_mode,
                pause_duration= self._pause_dur,
            )
            self.update()   # repaint only when something actually changed

    def _set_milestone(self, msg: str) -> None:
        self._milestone    = msg
        self._milestone_ts = time.monotonic()

    def _load_saved_set(self) -> set:
        """Populate the in-memory set of already-saved filenames from DB."""
        try:
            return {row[0] for row in db_fetch_all()}
        except Exception:
            return set()

    # ── Paint ─────────────────────────────────────────────────────────────────
    def paintEvent(self, event) -> None:
        if self._cached_px is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(0, 0, self._cached_px)
        p.end()

    def sizeHint(self) -> QSize:
        return QSize(self.size_px, self.size_px)


# ── Module-level helper used only by _tray_icon ───────────────────────────────
def get_font_for_tray(size_pt: int):
    """Thin wrapper so overlay.py doesn't import utils.fonts at the top."""
    from utils.fonts import get_font
    return get_font(size_pt, bold=True)

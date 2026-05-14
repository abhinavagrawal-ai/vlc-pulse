"""
ring_renderer.py  (render/ring_renderer.py — flat layout version)
──────────────────────────────────────────────────────────────────
PIL-based ring renderer — v8.1 Premium Edition.

VISUAL FIXES in this version:
  BUG-1 (Transparent middle looks bad):
        Inner disc is now a flat solid black fill (10, 10, 10) — no navy
        tint, no glass highlight, no vignette. Pure dark for maximum
        contrast against the arc and text labels.

  BUG-2 (Orange dot touching % text):
        Status row (dot + time text) moved DOWN by adding a larger
        vertical offset. Old: cy + size*0.052*SS. New: cy + size*0.13*SS.
        This puts the status row clearly below the % label with breathing room.
        Dot radius also reduced slightly so it doesn't visually merge with text.

  BUG-3 (History import crash):
        Fixed in history.py separately.

CRITICAL FIX (preserved):
        pil_to_qpixmap pins _keep_data to prevent GC-induced heap corruption.
"""

import math
import logging
import os
from typing import Optional

from PyQt6.QtGui import QImage, QPixmap

logger = logging.getLogger("vlc_overlay")

# ── Config constants (inline fallback if config.py not importable) ────────────
try:
    from config import SS, _C0, _C1, _C2
except ImportError:
    SS  = 2
    _C0 = (0x1E, 0x90, 0xFF)
    _C1 = (0xFF, 0xBF, 0x00)
    _C2 = (0x00, 0xE6, 0x64)

# ── Font loader (inline fallback) ─────────────────────────────────────────────
try:
    from utils.fonts import get_font
except ImportError:
    try:
        from fonts import get_font
    except ImportError:
        from functools import lru_cache
        @lru_cache(maxsize=8)
        def get_font(size_pt: int, bold: bool = False):
            try:
                from PIL import ImageFont
                names = (["segoeuib.ttf", "segoeui.ttf", "arial.ttf"] if bold
                         else ["segoeui.ttf", "arial.ttf"])
                for fname in names:
                    for fdir in [
                        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                        "/usr/share/fonts/truetype", "/System/Library/Fonts",
                    ]:
                        fp = os.path.join(fdir, fname)
                        if os.path.exists(fp):
                            try:
                                return ImageFont.truetype(fp, size_pt)
                            except Exception:
                                pass
                return ImageFont.load_default()
            except Exception:
                return None

# ── PIL ───────────────────────────────────────────────────────────────────────
try:
    from PIL import Image, ImageDraw
    _PIL_OK = True
except ImportError:
    _PIL_OK = False


# ── Colour helpers ────────────────────────────────────────────────────────────
def col_for(p: float) -> tuple:
    p = max(0.0, min(100.0, float(p)))
    if p <= 50.0:
        t, a, b = p / 50.0, _C0, _C1
    else:
        t, a, b = (p - 50.0) / 50.0, _C1, _C2
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


def col_hex(p: float) -> str:
    r, g, b = col_for(p)
    return f"#{r:02x}{g:02x}{b:02x}"


# ── Time formatters ───────────────────────────────────────────────────────────
def fmt_time(s) -> str:
    if not s or s < 0:
        return "--:--"
    s = int(s)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_dur(s) -> str:
    if not s or s <= 0:
        return "0m"
    s = int(s)
    h, rem = divmod(s, 3600)
    m = rem // 60
    return f"{h}h {m}m" if h else f"{m}m"


# ── PIL → QPixmap (with GC-safe buffer pin) ───────────────────────────────────
def pil_to_qpixmap(pil_img) -> QPixmap:
    img  = pil_img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qimg = QImage(data, img.width, img.height, QImage.Format.Format_RGBA8888)
    qimg._keep_data = data   # critical: prevents GC freeing the buffer
    return QPixmap.fromImage(qimg)


# ── Premium inner disc renderer ───────────────────────────────────────────────
def _draw_premium_disc(draw: "ImageDraw.Draw", cx: int, cy: int,
                       ir: int, arc_col: tuple) -> None:
    """
    Flat solid black disc — no glass, no vignette, no blue tint.
    Pure dark fill for maximum contrast against the arc and text.
    """
    draw.ellipse(
        [cx - ir, cy - ir, cx + ir, cy + ir],
        fill=(10, 10, 10, 255),
    )


# ── Main renderer ─────────────────────────────────────────────────────────────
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
    """
    Render the progress ring at `size`×`size` pixels.
    Returns None if PIL is unavailable.
    """
    if not _PIL_OK:
        return None

    W = H = size * SS
    arc_rgb  = col_for(smooth_pct)
    arc_col  = arc_rgb + (255,)
    arc_glow = arc_rgb + (60,)

    img  = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    cx = cy = W // 2

    # Ring geometry
    R  = int(size * 0.378 * SS)
    RW = max(int(size * 0.046 * SS), 7)   # slightly thicker track
    br = R + RW + int(4 * SS)

    # ── Outer background disc (full opaque circle) ────────────────────────────
    disc = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(disc).ellipse(
        [cx - br, cy - br, cx + br, cy + br],
        fill=(8, 8, 8, 255),
    )
    img  = Image.alpha_composite(img, disc)
    draw = ImageDraw.Draw(img)

    # ── Track ring base (dark groove) ────────────────────────────────────────
    draw.arc(
        [cx - R, cy - R, cx + R, cy + R],
        0, 360,
        fill=(32, 32, 32, 210),
        width=RW,
    )

    # ── Glow layer (wider arc, low opacity) ───────────────────────────────────
    if smooth_pct > 0.5:
        ed = (smooth_pct / 100.0) * 360.0
        gl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(gl).arc(
            [cx - R, cy - R, cx + R, cy + R],
            -90, -90 + ed,
            fill=arc_glow,
            width=RW + int(6 * SS),
        )
        img  = Image.alpha_composite(img, gl)
        draw = ImageDraw.Draw(img)

    # ── Progress arc (Rounded caps — FINAL PRO) ────────────────────
    if smooth_pct > 0.3:
        ed = (smooth_pct / 100.0) * 360.0

        arc_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        arc_draw  = ImageDraw.Draw(arc_layer)

        # Main arc
        arc_draw.arc(
            [cx - R, cy - R, cx + R, cy + R],
            -90, -90 + ed,
            fill=arc_col,
            width=RW
        )

        # Rounded caps
        cap_r = int(RW * 0.55)

        # Start cap
        sx, sy = cx, cy - R
        arc_draw.ellipse(
            [sx-cap_r, sy-cap_r, sx+cap_r, sy+cap_r],
            fill=arc_col
        )

        # End cap
        ta = math.radians(-90 + ed)
        ex, ey = cx + R * math.cos(ta), cy + R * math.sin(ta)
        arc_draw.ellipse(
            [ex-cap_r, ey-cap_r, ex+cap_r, ey+cap_r],
            fill=arc_col
        )

        # Composite
        img = Image.alpha_composite(img, arc_layer)
        draw = ImageDraw.Draw(img)

    # ── Premium inner disc (BUG-1 fix) ───────────────────────────────────────
    ir = R - RW // 2 - int(3 * SS)
    _draw_premium_disc(draw, cx, cy, ir, arc_col)

    # ── Percentage label ───────────────────────────────────────────────────────
    pct_str   = f"{smooth_pct:.0f}%" if smooth_pct >= 10 else f"{smooth_pct:.1f}%"
    fp        = get_font(int(size * 0.130 * SS), bold=True)
    bb        = draw.textbbox((0, 0), pct_str, font=fp)
    pct_w     = bb[2] - bb[0]
    pct_h     = bb[3] - bb[1]
    # Place % label at vertical centre — slightly above mid for visual balance
    pct_y     = cy - int(size * 0.095 * SS) - pct_h // 2
    draw.text(
        (cx - pct_w // 2, pct_y),
        pct_str,
        font=fp,
        fill=arc_col,
    )

    # ── Status row: dot + text (BUG-2 fix — moved down clearly below %) ───────
    if auth_error:
        sub_txt = "Auth error"
        dot_rgb = (255, 68, 85)
    elif not online:
        sub_txt = "VLC offline"
        dot_rgb = (90, 90, 130)
    elif not playing and pause_duration >= 10:
        pm      = int(pause_duration) // 60
        ps      = int(pause_duration) % 60
        sub_txt = f"+{pm}m paused" if pm > 0 else f"+{ps}s paused"
        dot_rgb = (255, 191, 0)
    else:
        rem     = max(0, total_s - cur)
        sub_txt = fmt_time(rem) + " left"
        dot_rgb = (0, 230, 100) if playing else (255, 191, 0)

    fs   = get_font(int(size * 0.054 * SS))
    bb_s = draw.textbbox((0, 0), sub_txt, font=fs)
    stw  = bb_s[2] - bb_s[0]
    sth  = bb_s[3] - bb_s[1]

    # BUG-2: status row y — was cy+0.052*SS (too close to %).
    # Now: pct_y + pct_h + explicit gap so they never touch.
    gap   = int(size * 0.1 * SS)          # breathing room below % text
    sy    = pct_y + pct_h + gap

    # Dot radius — slightly smaller so it doesn't bleed into text glyphs
    dr   = max(int(2.5 * SS), int(size * 0.024 * SS))
    gap_dot_txt = int(4 * SS)               # gap between dot right edge and text

    # Centre the [dot  gap  text] row horizontally
    row_w = dr * 2 + gap_dot_txt + stw
    row_x = cx - row_w // 2
    dcx   = row_x + dr
    dcy   = sy + sth // 2

    # Dot glow
    dg_r = dr + int(2 * SS)
    draw.ellipse(
        [dcx - dg_r, dcy - dg_r, dcx + dg_r, dcy + dg_r],
        fill=dot_rgb + (50,),
    )
    # Dot solid
    draw.ellipse(
        [dcx - dr, dcy - dr, dcx + dr, dcy + dr],
        fill=dot_rgb + (255,),
    )
    # Status text
    draw.text(
        (row_x + dr * 2 + gap_dot_txt, sy),
        sub_txt,
        font=fs,
        fill=(165, 165, 180, 235),
    )

    # ── Filename label ────────────────────────────────────────────────────────
    if auth_error:
        fn = "Wrong password — see log"
    elif online:
        fn = disp_name
    else:
        fn = "Waiting for VLC…"

    ff     = get_font(int(size * 0.041 * SS))
    fy     = sy + sth + int(size * 0.042 * SS)
    bb_fn  = draw.textbbox((0, 0), fn, font=ff)
    fn_tw  = bb_fn[2] - bb_fn[0]
    max_fw = int((R - RW // 2) * 1.85)

    if fn_tw > max_fw and len(fn) > 4:
        lo, hi = 1, len(fn) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if draw.textbbox((0, 0), fn[:mid] + "…", font=ff)[2] <= max_fw:
                lo = mid
            else:
                hi = mid - 1
        fn    = fn[:lo] + "…"
        fn_tw = draw.textbbox((0, 0), fn, font=ff)[2]

    draw.text(
        (cx - fn_tw // 2, fy),
        fn,
        font=ff,
        fill=(95, 95, 118, 210),
    )

    # ── Milestone toast ───────────────────────────────────────────────────────
    if milestone and milestone_age < 2.5:
        af         = 1.0 - (milestone_age / 2.5)
        mr, mg, mb = col_for(smooth_pct)
        fm         = get_font(int(size * 0.050 * SS), bold=True)
        bb_ms      = draw.textbbox((0, 0), milestone, font=fm)
        ms_y       = cy - int(size * 0.240 * SS)
        draw.text(
            (cx - (bb_ms[2] - bb_ms[0]) // 2, ms_y),
            milestone,
            font=fm,
            fill=(mr, mg, mb, int(255 * max(0.1, af))),
        )

    # ── Focus-mode label ──────────────────────────────────────────────────────
    if focus_mode:
        fc    = get_font(int(size * 0.040 * SS), bold=True)
        bb_fc = draw.textbbox((0, 0), "FOCUS", font=fc)
        draw.text(
            (cx - (bb_fc[2] - bb_fc[0]) // 2, H - int(size * 0.095 * SS)),
            "FOCUS",
            font=fc,
            fill=(30, 111, 255, 200),
        )

    # ── Outer ring polish: thin bright border on disc edge ────────────────────
    # Adds a very faint highlight rim around the entire widget circle.
    draw.arc(
        [cx - br + 1, cy - br + 1, cx + br - 1, cy + br - 1],
        start=200, end=340,
        fill=(255, 255, 255, 10),
        width=max(1, int(1.5 * SS)),
    )

    # Downsample with high-quality LANCZOS
    out = img.resize((size, size), Image.LANCZOS)
    return pil_to_qpixmap(out)

# VLC Progress Overlay · v8.1

A floating ring widget that shows your VLC playback progress in real time — always on top, zero clicks required.

![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-blue)
![Platform Windows](https://img.shields.io/badge/platform-Windows-lightgrey)
![License MIT](https://img.shields.io/badge/license-MIT-green)

---

## What it looks like

A sleek circular arc widget sits in the corner of your screen. The arc color shifts from **blue → amber → green** as progress climbs from 0 → 50 → 100 %. It shows percentage, time remaining, and the current filename — and fades out automatically in Focus Mode while you watch.

---

## Quick Start

**Prerequisites:** Python 3.8+ and VLC media player installed.

```
1. Double-click  START_OVERLAY.bat
2. Click "Auto-Configure VLC" in the setup wizard
3. Close and reopen VLC completely
4. Click "Continue →"
```

That's it. The widget appears floating in the bottom-right corner. All Python dependencies (`PyQt6`, `requests`, `Pillow`) are installed automatically on first run.

---

## Manual install (optional)

```bash
pip install -r requirements.txt
python main.py
```

---

## Controls

| Action | Effect |
|---|---|
| **Drag** | Move the widget anywhere |
| **Scroll wheel** | Resize (110 – 280 px) |
| **Double-click** | Toggle Focus Mode |
| **Right-click** | Menu: Focus / History / Settings / Exit |

---

## Features

- **Live progress arc** — polls VLC's HTTP API every 500 ms
- **Focus Mode** — widget fades out while playing, fades back in when paused
- **Pause annotation** — shows `+2m paused` after 10 s of pausing
- **Lecture history** — saves completed lectures (≥ 95 % watched + ≥ 50 % play time) to a local SQLite database
- **Milestone toasts** — optional messages at 25 %, 50 %, 75 %, and completion
- **System tray icon** — live percentage + show/hide + settings
- **Settings dialog** — change size, port, password, focus mode, milestones — no restart needed
- **Seek-aware** — backward seeks reset milestone buckets correctly

---

## Project structure

```
vlc-overlay/
├── main.py                   ← entry point
├── config.py                 ← config I/O, constants, QSS theme
├── db.py                     ← SQLite persistence (WAL, async writes)
├── state.py                  ← thread-safe shared playback state
├── START_OVERLAY.bat         ← one-click launcher (Windows)
├── requirements.txt
├── overlay_config.default.json
├── render/
│   └── ring_renderer.py      ← PIL ring renderer (supersampled, LANCZOS)
├── services/
│   └── vlc_poll.py           ← QThread HTTP poll loop with back-off
├── ui/
│   ├── overlay.py            ← main widget (frameless, translucent)
│   └── dialogs/
│       ├── setup.py          ← first-run VLC auto-configure wizard
│       ├── settings.py       ← settings dialog
│       └── history.py        ← lecture history table
└── utils/
    ├── helpers.py            ← dep installer, VLC rcfile patcher, paths
    └── fonts.py              ← LRU-cached PIL font loader
```

Also included: `vlc_overlay_premium.py` — standalone single-file version (no submodules needed, drop-in alternative to `main.py`).

---

## How VLC auto-configure works

On first run the setup wizard patches `vlcrc` (VLC's config file) to:
- Enable the built-in HTTP interface (`extraintf=http`)
- Set the HTTP password (`http-password=vlc`)
- Lock port to 8080

Your original `vlcrc` is backed up as `vlcrc.overlay_backup` before any changes.

---

## Configuration (`overlay_config.json`)

Generated automatically on first run. Copy from `overlay_config.default.json` to reset.

| Key | Default | Description |
|---|---|---|
| `size` | `170` | Widget diameter in pixels |
| `x`, `y` | `-1` | Position (`-1` = bottom-right auto) |
| `focus_mode` | `false` | Fade out while playing |
| `vlc_password` | `"vlc"` | Must match VLC HTTP password |
| `port` | `8080` | VLC HTTP port |
| `show_milestones` | `true` | 25/50/75/Saved toasts |

---

## Troubleshooting

**"Auth error — see log"** → Password mismatch. Open Settings (right-click) and update the VLC password, or delete `overlay_config.json` to re-run setup.

**"VLC offline"** → VLC isn't running, or the HTTP interface isn't enabled. Re-run the setup wizard.

**Widget stuck at 0 %** → Pause and play once. Make sure VLC isn't minimized to tray.

**"Python not found"** → Install Python 3.8+ from [python.org](https://www.python.org/downloads/) and check "Add Python to PATH".

Full details are always written to `vlc_overlay.log` (created next to `main.py`).

---

## License

MIT — free to use, modify, and distribute.

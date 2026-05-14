"""
main.py
───────
Entry point for VLC Overlay v8.1 (modular edition).

FIX (Critical-3): db_init() is called AFTER app.processEvents() so that
QMessageBox can render correctly.  db_init() now raises RuntimeError on
failure instead of calling QMessageBox itself — the dialog is shown here.

Usage:
    python main.py
"""

import sys
import traceback
import logging

# ── Python guard + dep check happen before any Qt import ─────────────────────
from utils.helpers import check_deps

# check_deps() does the pip-install dance and sets PIL_AVAILABLE
if not check_deps():
    print("ERROR: critical dependencies could not be installed.  Exiting.")
    sys.exit(1)

# ── Qt imports (safe after check_deps) ───────────────────────────────────────
from PyQt6.QtWidgets import QApplication, QMessageBox


from config          import DARK_QSS, APP_VERSION, LIVE_CFG
from db              import db_init
from utils.helpers   import vlc_is_configured
from ui.dialogs.setup   import SetupDialog
from ui.overlay         import OverlayWidget

logger = logging.getLogger("vlc_overlay")


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("VLC Overlay")
    app.setApplicationVersion(APP_VERSION)
    app.setStyleSheet(DARK_QSS)
    app.setQuitOnLastWindowClosed(False)   # stay alive in the system tray

    # FIX (Critical-3): pump the event loop BEFORE db_init so QMessageBox
    # renders correctly even on a freshly constructed QApplication.
    app.processEvents()

    try:
        db_init()
    except RuntimeError as exc:
        QMessageBox.critical(None, "Database Error", str(exc))
        sys.exit(1)

    # First-time setup if VLC is not yet configured
    if not vlc_is_configured(LIVE_CFG.vlc_pass):
        dlg = SetupDialog()
        dlg.exec()

    logger.info("VLC Overlay v%s starting — Python %s", APP_VERSION,
                sys.version.split()[0])

    app._overlay = OverlayWidget()   # attached to app to keep GC reference alive
    sys.exit(app.exec())


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.getLogger("vlc_overlay").critical(
            "Unhandled exception:\n%s", traceback.format_exc()
        )
        sys.exit(1)

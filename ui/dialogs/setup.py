"""
ui/dialogs/setup.py
───────────────────
First-run setup dialog — auto-configures VLC's HTTP interface.

FIX (Critical): vlc_auto_configure() now receives the live password from
LIVE_CFG.vlc_pass instead of the frozen module-level VLC_PASS constant.

FIX (Warning): the manual-instructions message also shows the live password.
"""

import threading
import logging

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
)
from PyQt6.QtCore import Qt, QTimer

from config          import LIVE_CFG
from utils.helpers   import vlc_auto_configure

logger = logging.getLogger("vlc_overlay")


class SetupDialog(QDialog):
    """
    Shown on first launch (or when VLC is not configured).
    Runs vlc_auto_configure() in a daemon thread to keep the UI responsive.
    """

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowTitle("VLC Overlay \u2014 First-Time Setup")
        self.setFixedSize(480, 230)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
        )

        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.setContentsMargins(24, 24, 24, 24)

        title = QLabel("First-Time Setup"); title.setObjectName("title")
        info  = QLabel(
            "Click below to automatically configure VLC.\n"
            "No manual steps needed."
        )
        info.setObjectName("subtitle")
        info.setWordWrap(True)

        self._msg = QLabel("")
        self._msg.setWordWrap(True)

        lay.addWidget(title)
        lay.addWidget(info)
        lay.addWidget(self._msg)
        lay.addStretch()

        br = QHBoxLayout()
        self._btn_cfg  = QPushButton("Auto-Configure VLC")
        self._btn_cont = QPushButton("Continue \u2192")
        self._btn_cont.setObjectName("primary")
        self._btn_cont.setEnabled(False)

        self._btn_cfg.clicked.connect(self._do_configure)
        self._btn_cont.clicked.connect(self.accept)

        br.addWidget(self._btn_cfg)
        br.addStretch()
        br.addWidget(self._btn_cont)
        lay.addLayout(br)

    # ── Configure ─────────────────────────────────────────────────────────────
    def _do_configure(self) -> None:
        self._btn_cfg.setEnabled(False)
        self._msg.setText("Configuring VLC\u2026")

        # Capture the live password NOW (on the UI thread) before spawning the
        # worker — LIVE_CFG is thread-safe but capturing here is cleaner.
        live_pass = LIVE_CFG.vlc_pass

        def _worker() -> None:
            ok, result = vlc_auto_configure(live_pass)
            # Schedule the callback on the Qt main thread via QTimer
            QTimer.singleShot(0, lambda: self._on_done(ok, result))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_done(self, ok: bool, result: str) -> None:
        self._btn_cfg.setEnabled(True)
        if ok:
            if result == "already_ok":
                self._msg.setText("VLC is already configured correctly!")
            else:
                self._msg.setText(
                    "Done!  CLOSE and REOPEN VLC, then click Continue \u2192"
                )
        else:
            live_pass = LIVE_CFG.vlc_pass   # show the current live password
            self._msg.setText(
                f"Auto-config failed: {result}\n\n"
                "Manual: VLC \u2192 Preferences \u2192 All \u2192 Interface "
                "\u2192 Main interfaces \u2192 Lua\n"
                f"HTTP Password = {live_pass}  then Save & restart VLC."
            )
        self._btn_cont.setEnabled(True)

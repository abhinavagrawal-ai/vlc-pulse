"""
ui/dialogs/settings.py
──────────────────────
Settings dialog — size, port, password, focus mode, milestones.

FIX (Warning): stateChanged lambda no longer shadows the outer `s` variable
name (renamed to `_chk`) to avoid a subtle closure capture bug on some
Python versions.
"""

import logging

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QSlider, QLineEdit, QCheckBox, QPushButton,
)
from PyQt6.QtCore import Qt

from config import LIVE_CFG, cfg_load, cfg_save, MIN_SIZE, MAX_SIZE, DEFAULT_SIZE

logger = logging.getLogger("vlc_overlay")


class SettingsDialog(QDialog):
    """
    Modal settings dialog.  Writes to config on Save and calls
    overlay_ref.apply_settings() so changes take effect immediately.
    """

    def __init__(self, parent=None, overlay_ref=None) -> None:
        super().__init__(parent)
        self._ov = overlay_ref
        self.setWindowTitle("Settings \u2014 VLC Overlay v8.0")
        self.setFixedSize(400, 340)
        cfg = cfg_load()

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.setContentsMargins(20, 20, 20, 20)

        title = QLabel("Settings"); title.setObjectName("title")
        sub   = QLabel("Changes apply immediately on Save.")
        sub.setObjectName("subtitle")
        lay.addWidget(title)
        lay.addWidget(sub)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        # ── Widget size ───────────────────────────────────────────────────────
        size_row = QHBoxLayout()
        self._sl  = QSlider(Qt.Orientation.Horizontal)
        self._sl.setRange(MIN_SIZE, MAX_SIZE)
        self._sl.setValue(cfg.get("size", DEFAULT_SIZE))
        self._sl_lbl = QLabel(f"{self._sl.value()} px")
        self._sl_lbl.setMinimumWidth(44)
        self._sl.valueChanged.connect(
            lambda v: self._sl_lbl.setText(f"{v} px")
        )
        size_row.addWidget(self._sl)
        size_row.addWidget(self._sl_lbl)
        form.addRow("Widget size:", size_row)

        # ── VLC HTTP port ─────────────────────────────────────────────────────
        self._port = QLineEdit(str(cfg.get("port", 8080)))
        self._port.setMaximumWidth(80)
        form.addRow("VLC HTTP port:", self._port)

        # ── Password ──────────────────────────────────────────────────────────
        pw_row    = QHBoxLayout()
        self._pw  = QLineEdit(cfg.get("vlc_password", "vlc"))
        self._pw.setEchoMode(QLineEdit.EchoMode.Password)
        self._sh  = QCheckBox("Show")
        # FIX: renamed lambda arg to _chk to avoid shadowing outer variables
        self._sh.stateChanged.connect(
            lambda _chk: self._pw.setEchoMode(
                QLineEdit.EchoMode.Normal
                if self._sh.isChecked()
                else QLineEdit.EchoMode.Password
            )
        )
        pw_row.addWidget(self._pw)
        pw_row.addWidget(self._sh)
        form.addRow("VLC password:", pw_row)

        # ── Focus mode ────────────────────────────────────────────────────────
        self._fm = QCheckBox("Fade out while playing")
        self._fm.setChecked(bool(cfg.get("focus_mode", False)))
        form.addRow("Focus mode:", self._fm)

        # ── Milestones ────────────────────────────────────────────────────────
        self._ms = QCheckBox("25% / 50% / 75% / Saved messages")
        self._ms.setChecked(bool(cfg.get("show_milestones", True)))
        form.addRow("Milestone toasts:", self._ms)

        lay.addLayout(form)

        self._status = QLabel("")
        self._status.setObjectName("ok")
        lay.addWidget(self._status)
        lay.addStretch()

        # ── Buttons ───────────────────────────────────────────────────────────
        br = QHBoxLayout(); br.setSpacing(8)
        bs = QPushButton("Save");   bs.setObjectName("primary")
        bc = QPushButton("Cancel")
        bs.clicked.connect(self._save)
        bc.clicked.connect(self.close)
        br.addStretch()
        br.addWidget(bs)
        br.addWidget(bc)
        lay.addLayout(br)

    def _save(self) -> None:
        # Validate port
        try:
            pv = int(self._port.text())
            if not (1 <= pv <= 65535):
                raise ValueError
        except ValueError:
            self._status.setObjectName("err")
            self._status.setText("\u26a0  Port must be 1\u201365535")
            self._status.setStyle(self._status.style())
            return

        new = cfg_load()
        new.update({
            "size":            max(MIN_SIZE, min(MAX_SIZE, self._sl.value())),
            "port":            pv,
            "vlc_password":    self._pw.text().strip() or "vlc",
            "focus_mode":      self._fm.isChecked(),
            "show_milestones": self._ms.isChecked(),
        })
        cfg_save(new)
        LIVE_CFG.reload()          # poll thread picks up new password/port live

        if self._ov:
            self._ov.apply_settings(new)

        self._status.setObjectName("ok")
        self._status.setText("\u2713  Settings saved.")
        self._status.setStyle(self._status.style())
        logger.info("Settings saved via dialog.")

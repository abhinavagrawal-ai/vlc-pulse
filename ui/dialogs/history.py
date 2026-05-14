"""
ui/dialogs/history.py
─────────────────────
History dialog — shows all completed lectures with stats summary.
"""

import logging

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QMessageBox,
)
from db              import db_fetch_all, db_stats, db_clear
from render.ring_renderer import fmt_dur

logger = logging.getLogger("vlc_overlay")


class HistoryDialog(QDialog):
    """Read-only table of saved lectures with a clear-all option."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Lecture History \u2014 VLC Overlay")
        self.resize(740, 460)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.setContentsMargins(16, 16, 16, 16)

        self._stats = QLabel("Loading\u2026")
        self._stats.setObjectName("subtitle")
        lay.addWidget(self._stats)

        title_lbl = QLabel("Completed Lectures")
        title_lbl.setObjectName("title")
        lay.addWidget(title_lbl)

        # Table
        cols = ["Lecture Name", "Completed At", "Duration", "Watch Time"]
        self._tbl = QTableWidget(0, len(cols))
        self._tbl.setHorizontalHeaderLabels(cols)
        self._tbl.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self._tbl.horizontalHeader().setDefaultSectionSize(120)
        self._tbl.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.setAlternatingRowColors(True)
        self._tbl.verticalHeader().setVisible(False)
        lay.addWidget(self._tbl)

        # Buttons
        br = QHBoxLayout()
        br.setSpacing(8)
        bc = QPushButton("Clear History"); bc.setObjectName("danger")
        bf = QPushButton("Refresh");       bf.setObjectName("primary")
        bx = QPushButton("Close")
        bc.clicked.connect(self._clear)
        bf.clicked.connect(self.refresh)
        bx.clicked.connect(self.close)
        br.addWidget(bc)
        br.addStretch()
        br.addWidget(bf)
        br.addWidget(bx)
        lay.addLayout(br)

        self.refresh()

    def refresh(self) -> None:
        rows = db_fetch_all()
        count, tw = db_stats()
        self._stats.setText(
            f"  {count} lectures completed  \u00b7  {fmt_dur(tw)} total watch time"
        )
        self._tbl.setRowCount(0)

        if not rows:
            self._tbl.insertRow(0)
            self._tbl.setItem(
                0, 0, QTableWidgetItem("No completed lectures yet.")
            )
            return

        for fn, cat, ts, ws in rows:
            row = self._tbl.rowCount()
            self._tbl.insertRow(row)
            for col, val in enumerate([fn, cat, fmt_dur(ts), fmt_dur(ws)]):
                self._tbl.setItem(row, col, QTableWidgetItem(str(val)))

    def _clear(self) -> None:
        reply = QMessageBox.question(
            self,
            "Clear History",
            "Delete ALL lecture history?\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            db_clear()
            self.refresh()

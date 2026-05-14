"""
db.py
─────
SQLite persistence layer — WAL mode, thread-safe via a module-level lock,
async writes via daemon threads so the UI never blocks on disk I/O.

FIX (Critical): db_init() no longer calls QMessageBox directly — it raises
RuntimeError instead.  main() calls db_init() after app.processEvents() and
catches the exception, showing the dialog itself.

FIX (Warning): db_saved_today() renamed to db_already_saved() and the SQL
now uses date(completed_at)=date('now') so lectures can be re-saved the
next day.  The old name is kept as a deprecated alias.
"""

import sqlite3
import threading
import logging
from datetime import datetime
from typing import List, Tuple

from utils.helpers import DB_PATH, BASE_DIR

logger  = logging.getLogger("vlc_overlay")
_db_lock = threading.Lock()


# ── Context manager ───────────────────────────────────────────────────────────
class _db_ctx:
    """Open a WAL-mode connection and close it on exit — even on exception."""

    def __enter__(self) -> sqlite3.Connection:
        self.con = sqlite3.connect(DB_PATH, timeout=5)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA synchronous=NORMAL")
        return self.con

    def __exit__(self, *_) -> None:
        try:
            self.con.close()
        except Exception:
            pass


# ── Public API ────────────────────────────────────────────────────────────────
def db_init() -> None:
    """
    Create the lectures table if it does not exist.

    FIX (Critical): raises RuntimeError on failure instead of calling
    QMessageBox — the caller (main) is responsible for showing the dialog.
    This avoids the race where QMessageBox is called before QApplication
    is fully pumped.
    """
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
    except Exception as exc:
        logger.critical("DB init failed: %s", exc)
        raise RuntimeError(
            f"Cannot initialise database.\nError: {exc}\n"
            f"Check folder is writable:\n{BASE_DIR}"
        ) from exc


def db_already_saved(filename: str) -> bool:
    """
    Return True if *filename* was saved today (local date).

    FIX (Warning): the original db_saved_today() matched ANY historic save,
    preventing re-saves on a new day.  Now uses date(completed_at)=date('now').
    """
    try:
        with _db_lock, _db_ctx() as con:
            row = con.execute(
                "SELECT 1 FROM lectures "
                "WHERE filename=? AND date(completed_at)=date('now')",
                (filename,),
            ).fetchone()
        return row is not None
    except Exception as exc:
        logger.warning("db_already_saved: %s", exc)
        return False


# Deprecated alias — keeps backward compat if anything still calls the old name.
def db_saved_today(filename: str) -> bool:
    logger.warning(
        "db_saved_today() is deprecated; use db_already_saved()."
    )
    return db_already_saved(filename)


def db_save_async(filename: str, total_sec: float, watch_sec: float) -> None:
    """Insert a completion record without blocking the UI thread."""

    def _write() -> None:
        try:
            with _db_lock, _db_ctx() as con:
                con.execute(
                    "INSERT INTO lectures "
                    "(filename, completed_at, total_sec, watch_sec) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        filename,
                        datetime.now().strftime("%Y-%m-%d %H:%M"),
                        int(total_sec),
                        int(watch_sec),
                    ),
                )
                con.commit()
            logger.info(
                "Saved: '%s'  (%.0fs watched / %.0fs total)",
                filename, watch_sec, total_sec,
            )
        except Exception as exc:
            logger.error("DB write failed: %s", exc)

    threading.Thread(target=_write, daemon=True).start()


def db_fetch_all() -> List[Tuple]:
    """Return all rows ordered newest-first as (filename, completed_at, total_sec, watch_sec)."""
    try:
        with _db_lock, _db_ctx() as con:
            return con.execute(
                "SELECT filename, completed_at, total_sec, watch_sec "
                "FROM lectures ORDER BY id DESC"
            ).fetchall()
    except Exception as exc:
        logger.error("db_fetch_all: %s", exc)
        return []


def db_stats() -> Tuple[int, int]:
    """Return (count, total_watch_seconds) for the stats bar."""
    try:
        with _db_lock, _db_ctx() as con:
            count = con.execute("SELECT COUNT(*) FROM lectures").fetchone()[0]
            total = con.execute(
                "SELECT SUM(watch_sec) FROM lectures"
            ).fetchone()[0] or 0
        return count, int(total)
    except Exception:
        return 0, 0


def db_clear() -> None:
    """Delete all history rows — called from the History dialog."""
    try:
        with _db_lock, _db_ctx() as con:
            con.execute("DELETE FROM lectures")
            con.commit()
        logger.info("Lecture history cleared.")
    except Exception as exc:
        logger.error("db_clear: %s", exc)

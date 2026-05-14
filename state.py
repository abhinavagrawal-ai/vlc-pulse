"""
state.py
────────
Single shared-state object written by the poll thread and read by the UI thread.

Only primitive Python types are stored — no Qt objects — so reads/writes
from any thread are safe via the internal lock.
"""

import threading
import logging

logger = logging.getLogger("vlc_overlay")


class _State:
    """
    Thread-safe container for the latest VLC playback snapshot.

    The poll thread calls update(**kw) from its own thread.
    The UI thread calls snapshot() inside _tick() — always returns a copy,
    never a reference to live mutable data.
    """

    _KEYS = frozenset({
        "pct", "cur", "total", "filename", "display_name",
        "playing", "online", "auth_error",
    })

    def __init__(self) -> None:
        self._lock      = threading.Lock()
        # Playback fields — initialised to "offline" defaults
        self.pct          = 0.0
        self.cur          = 0
        self.total        = 0
        self.filename     = ""
        self.display_name = ""
        self.playing      = False
        self.online       = False
        self.auth_error   = False

    def snapshot(self) -> dict:
        """Return an immutable copy of all fields — safe to use from UI thread."""
        with self._lock:
            return {k: getattr(self, k) for k in self._KEYS}

    def update(self, **kw) -> None:
        """
        Update one or more fields atomically.
        Unknown keys are silently ignored to avoid crashing the poll thread.
        """
        with self._lock:
            for k, v in kw.items():
                if k in self._KEYS:
                    setattr(self, k, v)
                else:
                    logger.debug("STATE.update: unknown key '%s' ignored.", k)


# Module-level singleton — imported by both poll thread and overlay widget.
STATE = _State()

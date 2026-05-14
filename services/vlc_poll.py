"""
services/vlc_poll.py
────────────────────
QThread-based VLC HTTP poll loop.

FIX (Critical): removed self._poll.setDaemon(True) — QThread has no such
method.  QThread is automatically cleaned up when the process exits; no
daemon flag is needed or valid.

Design note: the thread writes to the shared STATE object.  A future
improvement would be to emit a Signal(dict) instead so callers can
connect via proper Qt signals; the current approach is safe because
_State uses an internal lock.
"""

import time
import logging

import requests
from PyQt6.QtCore import QThread

from config import LIVE_CFG, POLL_SEC
from state  import STATE

logger = logging.getLogger("vlc_overlay")

# Maximum filename length stored/displayed — truncate beyond this.
_MAX_NAME = 80
_MAX_DISP = 27


class PollRunner(QThread):
    """
    Polls the VLC HTTP interface at POLL_SEC interval with exponential
    back-off on connection errors (max 8 s).

    Password changes are picked up live from LIVE_CFG on every iteration —
    no restart required.
    """

    def run(self) -> None:  # noqa: C901 (acceptable complexity for a poll loop)
        backoff     = POLL_SEC
        last_pass   = None
        auth_logged = False
        session     = requests.Session()

        while True:
            # ── Live password sync ────────────────────────────────────────
            cur_pass = LIVE_CFG.vlc_pass
            if cur_pass != last_pass:
                session.auth = ("", cur_pass)
                last_pass    = cur_pass
                auth_logged  = False
                logger.info("Poll: password updated.")

            # ── HTTP request ──────────────────────────────────────────────
            try:
                resp = session.get(LIVE_CFG.vlc_url, timeout=0.8)

                if resp.status_code == 401:
                    if not auth_logged:
                        logger.error("VLC returned 401 — password mismatch.")
                        auth_logged = True
                    STATE.update(online=False, playing=False, auth_error=True)
                    backoff = 8.0

                elif resp.status_code == 200:
                    auth_logged = False
                    _parse_and_update(resp)
                    backoff = POLL_SEC

                else:
                    # Any other HTTP status (e.g. 404 from wrong path)
                    logger.debug("Poll: unexpected status %d", resp.status_code)
                    STATE.update(online=False, auth_error=False)
                    backoff = min(backoff * 1.5, 8.0)

            except requests.exceptions.ConnectionError:
                # VLC not running — silent, just back off
                STATE.update(online=False, playing=False, auth_error=False)
                backoff = min(backoff * 1.5, 8.0)

            except requests.exceptions.Timeout:
                logger.debug("Poll: request timed out.")
                STATE.update(online=False, playing=False, auth_error=False)
                backoff = min(backoff * 1.5, 8.0)

            except Exception as exc:
                logger.debug("Poll: unexpected error: %s", exc)
                STATE.update(online=False, playing=False, auth_error=False)
                backoff = min(backoff * 1.5, 8.0)

            time.sleep(backoff)


def _parse_and_update(resp: requests.Response) -> None:
    """Parse a successful VLC status JSON and push it into STATE."""
    try:
        d = resp.json()
    except ValueError as exc:
        logger.warning("Poll: JSON decode error: %s", exc)
        STATE.update(online=False, auth_error=False)
        return

    length = d.get("length", 0) or 0
    cur    = d.get("time",   0) or 0

    # Extract filename from metadata — multiple fallback levels
    try:
        meta = d["information"]["category"]["meta"]
        name = meta.get("filename") or meta.get("title") or "Unknown"
    except (KeyError, TypeError):
        name = "Unknown"

    # Strip extension, URL-decode, trim
    if "." in name:
        name = name.rsplit(".", 1)[0]
    name    = name.replace("%20", " ").replace("+", " ").strip()[:_MAX_NAME]
    display = (name[:_MAX_DISP - 1] + "…") if len(name) >= _MAX_DISP else name

    STATE.update(
        cur          = cur,
        total        = length,
        pct          = (cur / length * 100.0) if length > 0 else 0.0,
        playing      = d.get("state", "") == "playing",
        filename     = name,
        display_name = display,
        online       = True,
        auth_error   = False,
    )

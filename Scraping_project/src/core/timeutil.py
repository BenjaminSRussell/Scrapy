"""Timezone-aware UTC helpers (#244). Use these instead of ``datetime.utcnow()``."""

import logging
from datetime import datetime, timedelta, timezone

from src.core import rust_timeutil

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    """Current time as an aware datetime in UTC (``tzinfo=timezone.utc``)."""
    return datetime.now(timezone.utc)


def utc_now_iso(now: datetime | None = None) -> str:
    """Current UTC time as ISO-8601 with a ``Z`` suffix.

    Same string shape the code produced with ``datetime.utcnow().isoformat() + "Z"``,
    e.g. ``2026-10-07T22:30:00.123456Z``. ``now`` injects the clock for tests; the
    default is the real current time. Rust port of the formatting when
    UTILS_RUST_TIMEUTIL is on (default off), for offset-zero aware datetimes.
    """
    moment = utc_now() if now is None else now
    if rust_timeutil.enabled() and moment.utcoffset() == timedelta(0):
        try:
            return rust_timeutil.format_utc_iso(moment)
        except RuntimeError as exc:
            logger.warning("[TIMEUTIL] Rust format_utc_iso unavailable, using Python: %s", exc)
    return _format_utc_iso_py(moment)


def _format_utc_iso_py(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")

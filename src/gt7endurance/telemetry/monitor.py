"""telemetry link status, derived only from when the last valid packet arrived.

the thresholds are application choices, not protocol facts: gt7 sends 60
packets per second, so half a second without one is already 30 missed.
"""

from enum import Enum

STALE_AFTER_NS = 500_000_000
DISCONNECTED_AFTER_NS = 3_000_000_000


class LinkStatus(Enum):
    WAITING = "waiting"
    CONNECTED = "connected"
    STALE = "stale"
    DISCONNECTED = "disconnected"


def data_age_ns(last_received_ns: int | None, now_ns: int) -> int | None:
    if last_received_ns is None:
        return None
    return max(0, now_ns - last_received_ns)


def link_status(
    last_received_ns: int | None,
    now_ns: int,
    stale_after_ns: int = STALE_AFTER_NS,
    disconnected_after_ns: int = DISCONNECTED_AFTER_NS,
) -> LinkStatus:
    age = data_age_ns(last_received_ns, now_ns)
    if age is None:
        return LinkStatus.WAITING
    if age <= stale_after_ns:
        return LinkStatus.CONNECTED
    if age <= disconnected_after_ns:
        return LinkStatus.STALE
    return LinkStatus.DISCONNECTED

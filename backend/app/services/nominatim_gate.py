from asyncio import sleep
from os import environ
from threading import Lock
from time import monotonic

from fastapi import HTTPException

NOMINATIM_BASE = environ.get("GEOGUARD_NOMINATIM_URL", "https://nominatim.openstreetmap.org").rstrip("/")
_lock = Lock()
_next = 0.0


async def wait_for_nominatim_slot() -> None:
    global _next
    with _lock:
        now = monotonic()
        slot = max(now, _next)
        if slot - now > 4:
            raise HTTPException(429, "Hãy chờ trước khi tiếp tục tìm địa danh.")
        _next = slot + 1
    if slot > now:
        await sleep(slot - now)

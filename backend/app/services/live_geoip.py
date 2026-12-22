from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from threading import Lock
from time import monotonic
from typing import Any
from uuid import uuid4

import httpx
from fastapi import HTTPException

from ..schemas import Coordinates, GeoIPProfile, LiveGeoIPResult
from .analyzer import geoip_profiles

PROVIDER_URL = "https://ipwho.is/"
PROVIDER_FIELDS = "success,ip,city,region,country,latitude,longitude,connection.asn,connection.isp,connection.org"
LIVE_LABEL = "GeoIP thực (mạng backend)"
LIVE_TTL_SECONDS = 300
LIVE_CACHE_LIMIT = 64
LOOKUP_INTERVAL_SECONDS = 3


class LiveGeoIPStore:
    def __init__(self):
        self._lock = Lock()
        self._profiles: dict[str, tuple[GeoIPProfile, datetime]] = {}
        self._last_lookup: float | None = None

    def _prune(self, now: datetime) -> None:
        for profile_id, (_, expiry) in list(self._profiles.items()):
            if expiry <= now:
                del self._profiles[profile_id]

    def begin_lookup(self) -> None:
        with self._lock:
            self._prune(datetime.now(timezone.utc))
            now = monotonic()
            if self._last_lookup is not None and now - self._last_lookup < LOOKUP_INTERVAL_SECONDS:
                raise HTTPException(429, "Hãy chờ vài giây trước khi tra cứu GeoIP lại.")
            self._last_lookup = now

    def remember(self, profile: GeoIPProfile, expires_at: datetime) -> None:
        with self._lock:
            self._prune(datetime.now(timezone.utc))
            if len(self._profiles) >= LIVE_CACHE_LIMIT:
                del self._profiles[next(iter(self._profiles))]
            self._profiles[profile.id] = (profile, expires_at)

    def resolve(self, profile_id: str) -> GeoIPProfile | None:
        with self._lock:
            self._prune(datetime.now(timezone.utc))
            entry = self._profiles.get(profile_id)
            return entry[0] if entry else None


live_profiles = LiveGeoIPStore()


def resolve_geoip_profile(profile_id: str) -> GeoIPProfile:
    if profile_id.startswith("live:"):
        profile = live_profiles.resolve(profile_id)
        if profile is None:
            raise HTTPException(409, "Kết quả GeoIP thực đã hết hạn hoặc không còn hiệu lực. Hãy tra cứu lại.")
        return profile

    profile = geoip_profiles().get(profile_id)
    if profile is None:
        raise HTTPException(422, "Hồ sơ GeoIP mẫu không hợp lệ.")
    return profile


def optional_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip()[:256] or None


def optional_asn(value: Any) -> int | None:
    return value if type(value) is int and 0 < value <= 4294967295 else None


def parse_provider_payload(payload: Any) -> tuple[Coordinates, str]:
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise HTTPException(502, "Dịch vụ GeoIP chưa trả về kết quả thành công. Hãy thử lại sau.")

    public_ip = payload.get("ip")
    try:
        if not isinstance(public_ip, str):
            raise ValueError
        parsed_ip = ip_address(public_ip)
        if not parsed_ip.is_global or parsed_ip.is_multicast or "%" in public_ip:
            raise ValueError
    except ValueError as exc:
        raise HTTPException(502, "Dịch vụ GeoIP không trả về địa chỉ IP công cộng hợp lệ.") from exc

    try:
        latitude = payload.get("latitude")
        longitude = payload.get("longitude")
        if isinstance(latitude, bool) or isinstance(longitude, bool):
            raise ValueError
        coordinates = Coordinates(latitude=latitude, longitude=longitude)
    except ValueError as exc:
        raise HTTPException(502, "Dịch vụ GeoIP không có tọa độ hợp lệ cho kết nối hiện tại.") from exc

    return coordinates, str(parsed_ip)


async def lookup_live_geoip() -> LiveGeoIPResult:
    live_profiles.begin_lookup()

    try:
        async with httpx.AsyncClient(
            headers={"User-Agent": "GeoGuard-Student-Project/1.0", "Accept": "application/json"},
            timeout=5.0,
        ) as client:
            response = await client.get(PROVIDER_URL, params={"fields": PROVIDER_FIELDS})
            response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "Dịch vụ GeoIP phản hồi quá chậm. Hãy thử lại sau.") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Không kết nối được dịch vụ GeoIP. Hãy kiểm tra mạng và thử lại.") from exc
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            raise HTTPException(429, "Dịch vụ GeoIP đang giới hạn số lượt tra cứu. Hãy thử lại sau.") from exc
        raise HTTPException(502, "Dịch vụ GeoIP đang gặp lỗi. Hãy thử lại sau.") from exc

    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(502, "Dịch vụ GeoIP trả về dữ liệu không hợp lệ.") from exc

    coordinates, public_ip = parse_provider_payload(payload)
    connection = payload.get("connection")
    if not isinstance(connection, dict):
        connection = {}

    retrieved_at = datetime.now(timezone.utc)
    expires_at = retrieved_at + timedelta(seconds=LIVE_TTL_SECONDS)
    profile = GeoIPProfile(id=f"live:{uuid4()}", label=LIVE_LABEL, coordinates=coordinates)
    # Keep only the expiring profile in memory. The public IP and network metadata
    # are returned to this requesting UI but never added to the profile or history.
    live_profiles.remember(profile, expires_at)
    return LiveGeoIPResult(
        profile=profile,
        public_ip=public_ip,
        city=optional_text(payload.get("city")),
        region=optional_text(payload.get("region")),
        country=optional_text(payload.get("country")),
        isp=optional_text(connection.get("isp")) or optional_text(connection.get("org")),
        asn=optional_asn(connection.get("asn")),
        retrieved_at=retrieved_at,
        expires_at=expires_at,
    )

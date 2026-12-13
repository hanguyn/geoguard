import json
from functools import lru_cache
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

from ..schemas import Coordinates, GeoIPProfile, SampleLocations

EARTH_RADIUS_M = 6_371_000
GEOIP_THRESHOLD_M = 50_000
SAMPLE_PATH = Path(__file__).resolve().parents[2] / "data" / "sample_geoip.json"


def load_samples() -> SampleLocations:
    return SampleLocations.model_validate_json(SAMPLE_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def geoip_profiles() -> dict[str, GeoIPProfile]:
    data = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
    profiles = [GeoIPProfile.model_validate(profile) for profile in data["geoip_profiles"]]
    return {profile.id: profile for profile in profiles}


def haversine_m(start: Coordinates, end: Coordinates) -> float:
    start_lat, end_lat = radians(start.latitude), radians(end.latitude)
    delta_lat = end_lat - start_lat
    delta_lon = radians(end.longitude - start.longitude)
    h = sin(delta_lat / 2) ** 2 + cos(start_lat) * cos(end_lat) * sin(delta_lon / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(min(1.0, max(0.0, h))))


def geoip_warning(device: Coordinates, profile: GeoIPProfile) -> str | None:
    if profile.coordinates is None:
        return None
    difference = haversine_m(device, profile.coordinates)
    if difference <= GEOIP_THRESHOLD_M:
        return None
    return f"{profile.label} lệch {difference / 1000:.2f} km so với vị trí đang đánh giá (ngưỡng 50 km)."

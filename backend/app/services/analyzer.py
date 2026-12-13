import json
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

from ..schemas import Coordinates

EARTH_RADIUS_M = 6_371_000
SAMPLE_PATH = Path(__file__).resolve().parents[2] / "data" / "sample_geoip.json"


def haversine_m(start: Coordinates, end: Coordinates) -> float:
    start_lat, end_lat = radians(start.latitude), radians(end.latitude)
    delta_lat = end_lat - start_lat
    delta_lon = radians(end.longitude - start.longitude)
    h = sin(delta_lat / 2) ** 2 + cos(start_lat) * cos(end_lat) * sin(delta_lon / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(min(1.0, max(0.0, h))))


def compare_sample_geoip(device: Coordinates) -> float:
    """Return the distance to the simulated GeoIP point, in meters."""
    data = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
    return haversine_m(device, Coordinates.model_validate(data["device"]))
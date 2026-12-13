import httpx

from ..schemas import Coordinates

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"


class GeocoderError(RuntimeError):
    pass


async def geocode(address: str) -> Coordinates | None:
    async with httpx.AsyncClient(
        headers={"User-Agent": "GeoGuard/0.1 (+https://github.com/hanguyn/geoguard)"},
        timeout=5.0,
    ) as client:
        try:
            response = await client.get(
                NOMINATIM_URL, params={"q": address, "format": "jsonv2", "limit": 1}
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise GeocoderError("Nominatim không phản hồi đúng hạn.") from exc
        except httpx.HTTPError as exc:
            raise GeocoderError("Không thể truy vấn Nominatim.") from exc

    matches = response.json()
    if not matches:
        return None
    return Coordinates(latitude=matches[0]["lat"], longitude=matches[0]["lon"])
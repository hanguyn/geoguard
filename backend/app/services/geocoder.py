import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from .nominatim_gate import NOMINATIM_BASE, wait_for_nominatim_slot

NOMINATIM_URL = NOMINATIM_BASE + "/search"
router = APIRouter(prefix="/api")


class GeocodeResult(BaseModel):
    display_name: str
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


results_adapter = TypeAdapter(list[GeocodeResult])


@router.get("/geocode")
async def geocode(q: str = Query(default="")) -> list[GeocodeResult]:
    address = q.strip()
    if not address:
        raise HTTPException(400, "Vui lòng nhập địa chỉ cần tìm.")

    await wait_for_nominatim_slot()
    async with httpx.AsyncClient(
        headers={"User-Agent": "GeoGuard-Student-Project/1.0"},
        timeout=5.0,
    ) as client:
        try:
            response = await client.get(
                NOMINATIM_URL,
                params={"q": address, "format": "json", "limit": 5, "countrycodes": "vn"},
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise HTTPException(504, "Dịch vụ tìm địa chỉ phản hồi quá chậm.") from exc
        except httpx.RequestError as exc:
            raise HTTPException(503, "Không kết nối được dịch vụ tìm địa chỉ. Hãy kiểm tra mạng.") from exc
        except httpx.HTTPStatusError as exc:
            raise HTTPException(502, "Dịch vụ tìm địa chỉ đang gặp lỗi.") from exc

    try:
        matches = results_adapter.validate_json(response.content)
    except ValidationError as exc:
        raise HTTPException(502, "Dịch vụ tìm địa chỉ trả về dữ liệu không hợp lệ.") from exc

    if not matches:
        raise HTTPException(404, "Không tìm thấy địa chỉ.")
    return matches

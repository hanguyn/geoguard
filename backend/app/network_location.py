from datetime import datetime, timezone
from ipaddress import ip_address
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, ValidationError

from .network_auth import require_user
from .schemas import Coordinates
from .services.live_geoip import (
    PROVIDER_FIELDS, PROVIDER_URL, live_profiles, optional_asn, optional_text,
    parse_provider_payload,
)

from .services.nominatim_gate import NOMINATIM_BASE, wait_for_nominatim_slot

router = APIRouter(prefix="/api/network/location", dependencies=[Depends(require_user)])


class IPRequest(BaseModel):
    ip: str | None = Field(default=None, max_length=64)


class IPInspection(BaseModel):
    public_ip: str
    city: str | None
    region: str | None
    country: str | None
    country_code: str | None
    isp: str | None
    organization: str | None
    asn: int | None
    coordinates: Coordinates
    classification: str
    classification_evidence: str
    source: str
    checked_at: datetime


class Place(BaseModel):
    display_name: str
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    country_code: str | None = None


def public_ip_or_error(value: str) -> str:
    try:
        ip = ip_address(value.strip())
        if not ip.is_global or ip.is_multicast or "%" in value:
            raise ValueError
        return str(ip)
    except ValueError as exc:
        raise HTTPException(422, "Nhập địa chỉ IPv4 hoặc IPv6 công cộng hợp lệ.") from exc


def classify(flags: Any) -> tuple[str, str]:
    if isinstance(flags, dict):
        for key, label in (("vpn", "VPN"), ("tor", "Tor"), ("proxy", "Proxy"),
                           ("hosting", "Datacenter"), ("mobile", "Mobile"), ("residential", "Residential")):
            if flags.get(key) is True:
                return label, f"Nhà cung cấp trả về {key}=true."
    return "Chưa xác định", "Dữ liệu phân loại không có hoặc chưa đủ bằng chứng."


@router.post("/ip")
async def inspect_ip(request: IPRequest, response: Response) -> IPInspection:
    selected = public_ip_or_error(request.ip) if request.ip and request.ip.strip() else None
    live_profiles.begin_lookup()
    try:
        async with httpx.AsyncClient(timeout=7.0, headers={"User-Agent": "GeoGuard-Network-Lab/1.0"}) as client:
            upstream = await client.get(
                PROVIDER_URL + (quote(selected, safe=":") if selected else ""),
                params={"fields": PROVIDER_FIELDS + ",country_code"},
            )
            upstream.raise_for_status()
            payload = upstream.json()
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "Dịch vụ GeoIP phản hồi quá chậm.") from exc
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            raise HTTPException(429, "Dịch vụ đang giới hạn truy vấn GeoIP.") from exc
        raise HTTPException(502, "Dịch vụ GeoIP báo lỗi.") from exc
    except (httpx.RequestError, ValueError) as exc:
        raise HTTPException(503, "Không nhận được dữ liệu GeoIP hợp lệ.") from exc
    coordinates, public_ip = parse_provider_payload(payload)
    data = payload
    if selected and ip_address(public_ip) != ip_address(selected):
        raise HTTPException(502, "Dịch vụ GeoIP trả về IP không khớp yêu cầu.")
    connection = data.get("connection")
    if not isinstance(connection, dict):
        connection = {}
    classification, evidence = classify(data.get("security"))
    response.headers["Cache-Control"] = "no-store"
    return IPInspection(
        public_ip=public_ip, city=optional_text(data.get("city")), region=optional_text(data.get("region")),
        country=optional_text(data.get("country")), country_code=optional_text(data.get("country_code")),
        isp=optional_text(connection.get("isp")), organization=optional_text(connection.get("org")),
        asn=optional_asn(connection.get("asn")), coordinates=coordinates,
        classification=classification, classification_evidence=evidence,
        source="IP đã nhập" if selected else "IP đầu ra của backend",
        checked_at=datetime.now(timezone.utc),
    )


async def nominatim(path: str, params: dict) -> Any:
    await wait_for_nominatim_slot()
    try:
        async with httpx.AsyncClient(timeout=7.0, headers={"User-Agent": "GeoGuard-Network-Lab/1.0"}) as client:
            response = await client.get(NOMINATIM_BASE + path, params={**params, "format": "jsonv2", "addressdetails": 1})
            response.raise_for_status()
            return response.json()
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "Dịch vụ bản đồ phản hồi quá chậm.") from exc
    except (httpx.RequestError, httpx.HTTPStatusError, ValueError) as exc:
        raise HTTPException(502, "Không nhận được kết quả từ dịch vụ bản đồ.") from exc


def place_from(item: Any) -> Place:
    if not isinstance(item, dict):
        raise HTTPException(502, "Dữ liệu địa danh không hợp lệ.")
    address = item.get("address")
    return Place.model_validate({
        "display_name": item.get("display_name"), "lat": item.get("lat"), "lon": item.get("lon"),
        "country_code": address.get("country_code") if isinstance(address, dict) else None,
    })


@router.get("/search")
async def search_locations(q: str = Query(min_length=1, max_length=180)) -> list[Place]:
    query = q.strip()
    if not query:
        raise HTTPException(400, "Nhập địa danh cần tìm.")
    data = await nominatim("/search", {"q": query, "limit": 5})
    try:
        return [place_from(item) for item in data] if isinstance(data, list) else []
    except ValidationError as exc:
        raise HTTPException(502, "Dữ liệu địa danh không hợp lệ.") from exc


@router.get("/reverse")
async def reverse_location(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)) -> Place:
    data = await nominatim("/reverse", {"lat": lat, "lon": lon})
    if isinstance(data, dict) and data.get("error"):
        raise HTTPException(404, "Không tìm thấy địa danh gần tọa độ này.")
    try:
        return place_from(data)
    except ValidationError as exc:
        raise HTTPException(502, "Dữ liệu địa danh không hợp lệ.") from exc

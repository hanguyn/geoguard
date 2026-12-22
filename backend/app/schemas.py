from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field

GeofenceStatus = Literal["Trong vùng", "Ngoài vùng", "Cần xác minh"]


class Coordinates(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class SamplePoint(Coordinates):
    label: str


class SampleLocations(BaseModel):
    hanoi_device: SamplePoint
    hcm_target: SamplePoint


class GeoIPProfileOption(BaseModel):
    id: str
    label: str


class GeoIPProfile(GeoIPProfileOption):
    coordinates: Coordinates | None


class LiveGeoIPResult(BaseModel):
    profile: GeoIPProfile
    public_ip: str
    city: str | None = None
    region: str | None = None
    country: str | None = None
    isp: str | None = None
    asn: int | None = None
    retrieved_at: AwareDatetime
    expires_at: AwareDatetime


class EvaluationRequest(BaseModel):
    device: Coordinates
    target: Coordinates
    accuracy_m: float = Field(ge=0, allow_inf_nan=False)


class EvaluationResult(BaseModel):
    distance_m: float
    radius_m: float
    status: GeofenceStatus


class VerifyRequest(BaseModel):
    target: Coordinates
    device: Coordinates | None = None
    observed_at: AwareDatetime | None = None
    session_id: UUID | None = None
    accuracy_m: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    geoip_profile_id: str = "none"


class TestRunResult(EvaluationResult):
    id: int
    created_at: datetime
    source_label: str
    accuracy_m: float | None
    reason: str
    geoip_warning: str | None

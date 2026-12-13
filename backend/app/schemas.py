from typing import Literal

from pydantic import BaseModel, Field


class Coordinates(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class SamplePoint(Coordinates):
    label: str


class SampleLocations(BaseModel):
    hanoi_device: SamplePoint
    hcm_target: SamplePoint


class EvaluationRequest(BaseModel):
    device: Coordinates
    target: Coordinates
    accuracy_m: float = Field(ge=0, allow_inf_nan=False)


class EvaluationResult(BaseModel):
    distance_m: float
    radius_m: float
    status: Literal["Trong vùng", "Ngoài vùng", "Cần xác minh"]

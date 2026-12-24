import base64
import binascii
import ipaddress
import re
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

GatewayHealth = Literal["healthy", "unhealthy", "unavailable", "planned", "stale"]
AgentState = Literal["disconnected", "connecting", "connected", "error", "unavailable"]
LAB_IDS = ("lab-01", "lab-02", "lab-03")


def normalize_region(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,23}", value):
        raise ValueError("Mã khu vực phải gồm chữ cái, số hoặc dấu gạch ngang.")
    return value


def valid_gateway_id(value: str | None) -> str | None:
    if value is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", value):
        raise ValueError("Mã gateway chỉ nhận chữ thường, số và dấu gạch ngang.")
    return value


def validate_endpoint(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if value.startswith("["):
        match = re.fullmatch(r"\[([^\]]+)\]:(\d{1,5})", value)
        if match is None:
            raise ValueError("Địa chỉ endpoint IPv6 phải có dạng [địa-chỉ]:cổng.")
        host, port = match.groups()
        if "%" in host:
            raise ValueError("Không hỗ trợ phạm vi giao diện trong endpoint.")
        try:
            ipaddress.IPv6Address(host)
        except ValueError as exc:
            raise ValueError("Endpoint IPv6 không hợp lệ.") from exc
    else:
        match = re.fullmatch(r"([a-zA-Z0-9.-]+):(\d{1,5})", value)
        if match is None:
            raise ValueError("Endpoint phải có dạng máy-chủ:cổng.")
        host, port = match.groups()
        if len(host) > 253 or any(
            not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
            for label in host.split(".")
        ):
            raise ValueError("Tên máy chủ không hợp lệ.")
    if not 1 <= int(port) <= 65535:
        raise ValueError("Cổng endpoint ngoài phạm vi hợp lệ.")
    return value


class GatewayRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str
    label: str = Field(min_length=2, max_length=120)
    region: str
    country_code: str | None = None
    city: str | None = Field(default=None, min_length=1, max_length=120)
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    endpoint: str | None = Field(default=None, max_length=255)
    public_key: str | None = Field(default=None, max_length=44)

    @field_validator("id")
    @classmethod
    def id_format(cls, value: str) -> str:
        valid_gateway_id(value)
        return value

    @field_validator("region")
    @classmethod
    def region_format(cls, value: str) -> str:
        normalized = normalize_region(value)
        if normalized == "LAB":
            raise ValueError("LAB là khu vực dành riêng cho môi trường Docker.")
        assert normalized is not None
        return normalized

    @field_validator("country_code")
    @classmethod
    def country_format(cls, value: str | None) -> str | None:
        if value is None:
            return None
        code = value.upper()
        if not re.fullmatch(r"[A-Z]{2}", code):
            raise ValueError("Mã quốc gia phải gồm hai chữ cái.")
        return code

    @field_validator("endpoint")
    @classmethod
    def endpoint_format(cls, value: str | None) -> str | None:
        return validate_endpoint(value)

    @field_validator("public_key")
    @classmethod
    def public_key_format(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            decoded = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("Public key WireGuard không hợp lệ.") from exc
        if len(decoded) != 32 or base64.b64encode(decoded).decode("ascii") != value:
            raise ValueError("Public key WireGuard phải là 32 byte Base64.")
        return value

    @model_validator(mode="after")
    def coordinate_pair(self) -> "GatewayRegistration":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Cần cung cấp cả vĩ độ và kinh độ.")
        if self.id in LAB_IDS:
            raise ValueError("Mã gateway này dành riêng cho môi trường Docker.")
        return self


class GatewayMetrics(BaseModel):
    model_config = ConfigDict(extra="ignore")
    gateway_id: str | None = None
    latency_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    packet_loss_pct: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    load_pct: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    bandwidth_mbps: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    monitored_at: AwareDatetime | None = None
    cpu_percent: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    memory_percent: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    throughput_mbps: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    active_connections: int | None = Field(default=None, ge=0)
    cpu_scope: str | None = None
    memory_scope: str | None = None
    measurement_scope: str | None = None
    probe_kind: str | None = None
    configured_delay_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    configured_loss_pct: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    healthy: bool | None = None


class AgentStatus(BaseModel):
    model_config = ConfigDict(extra="ignore")
    configured_gateway_ids: list[str] = Field(default_factory=list, max_length=64)
    state: Literal["disconnected", "connecting", "connected", "error"]
    gateway_id: str | None = None
    handshake_at: AwareDatetime | None = None
    rx_bytes: int = Field(default=0, ge=0)
    tx_bytes: int = Field(default=0, ge=0)
    error: str | None = Field(default=None, max_length=512)
    checks: dict[str, Any] = Field(default_factory=dict)
    scope: str | None = None


class NetworkStatus(BaseModel):
    available: bool
    state: AgentState
    gateway_id: str | None = None
    configured_gateway_ids: list[str] = Field(default_factory=list)
    handshake_at: AwareDatetime | None = None
    rx_bytes: int | None = None
    tx_bytes: int | None = None
    metrics: GatewayMetrics = Field(default_factory=GatewayMetrics)
    gateway_metrics: list[GatewayMetrics] = Field(default_factory=list)
    reason: str | None = None
    scope: str | None = None
    checks: dict[str, Any] = Field(default_factory=dict)


class MonitoringSnapshot(BaseModel):
    state: AgentState
    gateway_id: str | None
    observed_at: AwareDatetime
    metrics: GatewayMetrics


class GatewayMonitoringSnapshot(BaseModel):
    state: GatewayHealth
    gateway_id: str
    observed_at: AwareDatetime
    metrics: GatewayMetrics


class GatewayView(BaseModel):
    id: str
    label: str
    region: str
    country_code: str | None
    city: str | None
    latitude: float | None
    longitude: float | None
    endpoint: str | None
    public_key: str | None
    kind: Literal["lab", "remote"]
    available: bool
    status: GatewayHealth
    metrics: GatewayMetrics
    reason: str


class RoutingWeights(BaseModel):
    model_config = ConfigDict(extra="forbid")
    latency: float = Field(default=0.35, ge=0, le=1, allow_inf_nan=False)
    packet_loss: float = Field(default=0.30, ge=0, le=1, allow_inf_nan=False)
    load: float = Field(default=0.20, ge=0, le=1, allow_inf_nan=False)
    bandwidth: float = Field(default=0.15, ge=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def positive_sum(self) -> "RoutingWeights":
        if sum(self.model_dump().values()) <= 0:
            raise ValueError("Tổng trọng số phải lớn hơn 0.")
        return self


class RecommendationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    region: str | None = None
    weights: RoutingWeights = Field(default_factory=RoutingWeights)

    @field_validator("region")
    @classmethod
    def region_format(cls, value: str | None) -> str | None:
        return normalize_region(value)


class RoutingCandidate(BaseModel):
    gateway_id: str
    label: str
    eligible: bool
    score: int | None = None
    reason: str
    components: dict[str, int | None] = Field(default_factory=dict)


class RoutingRecommendation(BaseModel):
    selected_gateway_id: str | None
    candidates: list[RoutingCandidate]


class ConnectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gateway_id: str | None = None
    region: str | None = None
    weights: RoutingWeights | None = None

    @field_validator("gateway_id")
    @classmethod
    def id_format(cls, value: str | None) -> str | None:
        return valid_gateway_id(value)

    @field_validator("region")
    @classmethod
    def region_format(cls, value: str | None) -> str | None:
        return normalize_region(value)

class SecurityVerification(BaseModel):
    available: bool
    gateway_id: str | None = None
    checked_at: AwareDatetime | None = None
    handshake_at: AwareDatetime | None = None
    checks: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    scope: str | None = None


class SessionView(BaseModel):
    id: str
    gateway_id: str
    started_at: datetime
    ended_at: datetime | None
    state: Literal["connected", "disconnected", "error"]


class RecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class FailoverEvent(BaseModel):
    id: str
    source_gateway_id: str
    target_gateway_id: str | None
    started_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    outcome: Literal["pending", "success", "failure", "no_candidate", "interrupted"]
    reason: str


class RecoveryStatus(BaseModel):
    available: bool
    enabled: bool | None = None
    attempts: int | None = Field(default=None, ge=0)
    last_attempt_at: AwareDatetime | None = None
    armed: bool | None = None
    weights: RoutingWeights | None = None
    region: str | None = None
    last_event: FailoverEvent | None = None
    reason: str | None = None


class BenchmarkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gateway_id: str | None = None

    @field_validator("gateway_id")
    @classmethod
    def id_format(cls, value: str | None) -> str | None:
        return valid_gateway_id(value)


class BenchmarkMeasurement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gateway_id: str
    measured_at: AwareDatetime
    upload_mbps: float = Field(strict=True, gt=0, allow_inf_nan=False)
    download_mbps: float = Field(strict=True, gt=0, allow_inf_nan=False)
    duration_ms: int = Field(strict=True, gt=0, le=60_000)
    upload_retransmits: int = Field(strict=True, ge=0, le=2**63 - 1)
    download_retransmits: int = Field(strict=True, ge=0, le=2**63 - 1)

    @field_validator("measured_at", mode="before")
    @classmethod
    def timestamp_format(cls, value: Any) -> Any:
        if not isinstance(value, (datetime, str)):
            raise ValueError("Thời điểm đo phải có múi giờ.")
        return value


class BenchmarkResult(BenchmarkMeasurement):
    id: int


class LabOutageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gateway_id: str

    @field_validator("gateway_id")
    @classmethod
    def lab_gateway(cls, value: str) -> str:
        if value not in LAB_IDS:
            raise ValueError("Chỉ được chọn gateway của Docker Lab.")
        return value


class LabRestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LabOutageStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool = Field(strict=True)
    gateway_id: str | None
    started_at: AwareDatetime | None
    expires_at: AwareDatetime | None

    @model_validator(mode="after")
    def check_state(self) -> "LabOutageStatus":
        if self.active:
            if (self.gateway_id not in LAB_IDS or self.started_at is None or self.expires_at is None
                    or self.expires_at - self.started_at != timedelta(seconds=60)):
                raise ValueError("Trạng thái sự cố lab không hợp lệ.")
        elif any(value is not None for value in (self.gateway_id, self.started_at, self.expires_at)):
            raise ValueError("Sự cố đã kết thúc phải xóa thông tin gateway và thời gian.")
        return self

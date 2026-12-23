import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from os import environ
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError

from .database import SessionLocal
from .network_auth import AuthUser, audit_event, require_admin, require_operator, require_user
from .network_control_models import NetworkGateway, NetworkMonitoringSnapshot, NetworkSession
from .network_control_schemas import (
    AgentStatus,
    ConnectRequest,
    GatewayMetrics,
    GatewayRegistration,
    GatewayView,
    MonitoringSnapshot,
    NetworkStatus,
    RecommendationRequest,
    RecoveryRequest,
    RecoveryStatus,
    RoutingCandidate,
    RoutingRecommendation,
    SecurityVerification,
    valid_gateway_id,
    SessionView,
)

router = APIRouter(prefix="/api/network", tags=["Network"])
logger = logging.getLogger(__name__)
session_lock = asyncio.Lock()
METRIC_TTL = timedelta(seconds=60)
MONITOR_INTERVAL_SECONDS = 10
MONITOR_HISTORY_LIMIT = 720
SCORE_MAX = 1000
LAB_ID = "lab-01"

LAB_GATEWAY = {
    "id": LAB_ID,
    "label": "Docker lab · WireGuard",
    "region": "LAB",
    "city": "Docker local",
    "kind": "lab",
}


class AgentError(Exception):
    pass


async def agent_request(
    method: str,
    path: str,
    body: dict | None = None,
    params: dict | None = None,
) -> dict:
    """Use operator-configured internal transport. Request fields cannot change host or token."""
    agent_url = environ.get("GEOGUARD_AGENT_URL", "").rstrip("/")
    token = environ.get("GEOGUARD_AGENT_TOKEN", "").strip()
    if not token:
        token_path = environ.get("GEOGUARD_AGENT_TOKEN_FILE")
        if token_path:
            try:
                token = Path(token_path).read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise AgentError("Không đọc được thông tin xác thực agent.") from exc
    if not agent_url or not token:
        raise AgentError("Chưa cấu hình VPN agent cho Control Plane.")

    try:
        url = httpx.URL(agent_url)
        if url.scheme not in ("http", "https") or not url.host or url.userinfo or url.query or url.fragment:
            raise AgentError("Địa chỉ VPN agent không hợp lệ.")
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=3.0),
            headers={"Authorization": f"Bearer {token}"},
            trust_env=False,
            follow_redirects=False,
        ) as client:
            response = await client.request(method, agent_url + path, json=body, params=params)
            response.raise_for_status()
            payload = response.json()
    except httpx.TimeoutException as exc:
        raise AgentError("VPN agent phản hồi quá chậm.") from exc
    except httpx.HTTPStatusError as exc:
        raise AgentError("VPN agent không xác nhận được thao tác.") from exc
    except (httpx.RequestError, httpx.InvalidURL) as exc:
        raise AgentError("Không kết nối được VPN agent.") from exc
    except ValueError as exc:
        raise AgentError("VPN agent trả về dữ liệu không hợp lệ.") from exc

    if not isinstance(payload, dict):
        raise AgentError("VPN agent trả về dữ liệu không hợp lệ.")
    return payload


def parse_status(payload: dict) -> AgentStatus:
    try:
        status = AgentStatus.model_validate(payload)
        for gateway_id in status.configured_gateway_ids + [status.gateway_id]:
            valid_gateway_id(gateway_id)
    except (ValidationError, ValueError) as exc:
        raise AgentError("VPN agent trả về trạng thái không hợp lệ.") from exc
    if status.state == "connected" and (
        status.gateway_id is None or status.gateway_id not in status.configured_gateway_ids
    ):
        raise AgentError("VPN agent không xác nhận được gateway đang kết nối.")
    return status


async def read_metrics() -> GatewayMetrics:
    try:
        return GatewayMetrics.model_validate(await agent_request("GET", "/metrics"))
    except (AgentError, ValidationError):
        return GatewayMetrics()


def to_network_status(status: AgentStatus, metrics: GatewayMetrics) -> NetworkStatus:
    return NetworkStatus(
        available=True,
        state=status.state,
        gateway_id=status.gateway_id,
        configured_gateway_ids=status.configured_gateway_ids,
        handshake_at=status.handshake_at,
        rx_bytes=status.rx_bytes,
        tx_bytes=status.tx_bytes,
        metrics=metrics,
        reason=status.error or None,
        scope=status.scope,
        checks=status.checks,
    )


async def observe_status() -> NetworkStatus:
    try:
        status = parse_status(await agent_request("GET", "/status"))
    except AgentError as exc:
        return NetworkStatus(available=False, state="unavailable", reason=str(exc))
    return to_network_status(status, await read_metrics())


def list_inventory() -> list[NetworkGateway]:
    # Lazy, idempotent initialization supports existing databases and concurrent requests.
    with SessionLocal.begin() as session:
        session.execute(insert(NetworkGateway).values(**LAB_GATEWAY).on_conflict_do_nothing())
    with SessionLocal() as session:
        return list(session.scalars(select(NetworkGateway).order_by(NetworkGateway.id)))


def gateway_view(gateway: NetworkGateway, status: NetworkStatus, now: datetime) -> GatewayView:
    metrics = status.metrics if status.metrics.gateway_id == gateway.id else GatewayMetrics()
    if gateway.id not in status.configured_gateway_ids:
        health = "unavailable" if gateway.kind == "lab" and not status.available else "planned"
        reason = "VPN agent chưa kết nối." if health == "unavailable" else "Gateway chưa được cung cấp cho VPN agent."
    elif not status.available:
        health, reason = "unavailable", "Chưa nhận được trạng thái từ VPN agent."
    elif metrics.monitored_at is None or (metrics.latency_ms is None and metrics.packet_loss_pct is None):
        health, reason = "unavailable", "Chưa có phép đo tình trạng gateway."
    elif not -timedelta(seconds=5) <= now - metrics.monitored_at <= METRIC_TTL:
        health, reason = "stale", "Số liệu gateway đã cũ hoặc có thời gian không hợp lệ."
    elif metrics.packet_loss_pct is not None and metrics.packet_loss_pct >= 100:
        health, reason = "unhealthy", "Phép đo gateway cho biết mất toàn bộ gói tin."
    else:
        health, reason = "healthy", "Gateway được cấu hình và có số liệu đo kết nối mới."

    return GatewayView(
        id=gateway.id,
        label=gateway.label,
        region=gateway.region,
        country_code=gateway.country_code,
        city=gateway.city,
        latitude=gateway.latitude,
        longitude=gateway.longitude,
        endpoint=gateway.endpoint,
        public_key=gateway.public_key,
        kind=gateway.kind,
        available=health == "healthy",
        status=health,
        metrics=metrics,
        reason=reason,
    )


def inventory_views(status: NetworkStatus) -> list[GatewayView]:
    now = datetime.now(timezone.utc)
    return [gateway_view(gateway, status, now) for gateway in list_inventory()]


def normalize_cost(value: float | None, maximum: float, inverse: bool = False) -> int | None:
    if value is None:
        return None
    fraction = min(value / maximum, 1.0)
    return round((1 - fraction if inverse else fraction) * SCORE_MAX)


def recommend(gateways: list[GatewayView], request: RecommendationRequest) -> RoutingRecommendation:
    weights = request.weights.model_dump()
    total_weight = sum(weights.values())
    candidates = []
    for gateway in gateways:
        if request.region is not None and gateway.region != request.region:
            continue
        measured = gateway.metrics
        components = {
            "latency": normalize_cost(measured.latency_ms, 300),
            "packet_loss": normalize_cost(measured.packet_loss_pct, 100),
            "load": normalize_cost(measured.load_pct, 100),
            "bandwidth": normalize_cost(measured.bandwidth_mbps, 100, inverse=True),
        }
        score = None
        reason = gateway.reason
        if gateway.available:
            score = round(sum(
                weight * (SCORE_MAX if components[key] is None else components[key])
                for key, weight in weights.items()
            ) / total_weight)
            if any(value is None for value in components.values()):
                reason += " Chỉ số chưa đo được chịu chi phí tối đa."
        candidates.append(RoutingCandidate(
            gateway_id=gateway.id,
            label=gateway.label,
            eligible=gateway.available,
            score=score,
            reason=reason,
            components=components,
        ))

    # Sort by score then stable gateway ID; unavailable entries are displayed last.
    candidates.sort(key=lambda item: (item.score is None, item.score or 0, item.gateway_id))
    selected = next((item.gateway_id for item in candidates if item.eligible), None)
    return RoutingRecommendation(selected_gateway_id=selected, candidates=candidates)


def check_gateway(status: NetworkStatus, request: ConnectRequest) -> str:
    if not status.available:
        raise HTTPException(503, status.reason)
    gateways = inventory_views(status)
    if request.gateway_id is not None:
        gateway = next((item for item in gateways if item.id == request.gateway_id), None)
        if gateway is None:
            raise HTTPException(404, "Gateway chưa được đăng ký.")
        if not gateway.available:
            raise HTTPException(409, gateway.reason)
        return gateway.id

    selection = recommend(gateways, RecommendationRequest(region=request.region)).selected_gateway_id
    if selection is None:
        raise HTTPException(409, "Không có gateway đang hoạt động phù hợp với khu vực đã chọn.")
    return selection


def record_session(status: NetworkStatus, force_new: bool = False) -> None:
    """Store observed lifecycle without assuming an unreachable tunnel ended."""
    if status.state in ("unavailable", "connecting"):
        return
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as session:
        records = list(session.scalars(select(NetworkSession).where(NetworkSession.ended_at.is_(None))))
        current = None
        for record in records:
            if not force_new and status.state == "connected" and status.gateway_id == record.gateway_id and current is None:
                current = record
            else:
                record.ended_at = now
                record.state = "error" if status.state == "error" else "disconnected"
        if status.state == "connected" and status.gateway_id and current is None:
            session.add(NetworkSession(
                id=str(uuid4()), gateway_id=status.gateway_id, started_at=now, state="connected",
            ))


def record_monitoring_snapshot(status: NetworkStatus) -> None:
    now = datetime.now(timezone.utc)
    measured = status.metrics
    metrics = GatewayMetrics()
    if (status.available and measured.gateway_id is not None
            and measured.gateway_id in status.configured_gateway_ids
            and measured.monitored_at is not None
            and -timedelta(seconds=5) <= now - measured.monitored_at <= METRIC_TTL):
        metrics = GatewayMetrics(
            gateway_id=valid_gateway_id(measured.gateway_id),
            latency_ms=measured.latency_ms,
            packet_loss_pct=measured.packet_loss_pct,
            load_pct=measured.load_pct,
            bandwidth_mbps=measured.bandwidth_mbps,
            monitored_at=measured.monitored_at.astimezone(timezone.utc),
            cpu_percent=measured.cpu_percent,
            memory_percent=measured.memory_percent,
            throughput_mbps=measured.throughput_mbps,
            active_connections=measured.active_connections,
            cpu_scope=measured.cpu_scope if measured.cpu_scope in ("agent", "gateway") else None,
            memory_scope=measured.memory_scope if measured.memory_scope in ("agent", "gateway") else None,
            measurement_scope=measured.measurement_scope if measured.measurement_scope == "local_lab" else None,
            probe_kind=measured.probe_kind if measured.probe_kind in ("tunnel", "underlay") else None,
        )
    gateway_id = valid_gateway_id(status.gateway_id) if status.available else None
    data = metrics.model_dump(mode="json", exclude_none=True)
    with SessionLocal.begin() as session:
        last = session.scalar(select(NetworkMonitoringSnapshot).order_by(NetworkMonitoringSnapshot.id.desc()).limit(1))
        if last and (last.state, last.gateway_id, last.metrics) == (status.state, gateway_id, data):
            return
        session.add(NetworkMonitoringSnapshot(
            observed_at=now, state=status.state, gateway_id=gateway_id, metrics=data,
        ))
        session.flush()
        cutoff = session.scalar(select(NetworkMonitoringSnapshot.id).order_by(
            NetworkMonitoringSnapshot.id.desc()).offset(MONITOR_HISTORY_LIMIT).limit(1))
        if cutoff is not None:
            session.execute(delete(NetworkMonitoringSnapshot).where(NetworkMonitoringSnapshot.id <= cutoff))


async def monitor_network() -> None:
    """Observe actual agent state independently of open browser sessions."""
    while True:
        try:
            async with session_lock:
                status = await observe_status()
                record_session(status)
                record_monitoring_snapshot(status)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Do not persist unverified data or log sensitive agent response payloads.
            logger.warning("Network monitoring cycle failed; will retry.")
        await asyncio.sleep(MONITOR_INTERVAL_SECONDS)


async def apply_agent_action(path: str, body: dict | None = None) -> NetworkStatus:
    status = parse_status(await agent_request("POST", path, body=body))
    result = to_network_status(status, await read_metrics())
    record_session(result, force_new=path == "/reconnect")
    return result


@router.get("/gateways", response_model=list[GatewayView])
async def list_gateways(user: AuthUser = Depends(require_user)):
    return inventory_views(await observe_status())


@router.post("/gateways", response_model=GatewayView, status_code=201)
async def register_gateway(request: GatewayRegistration, user: AuthUser = Depends(require_admin)):
    gateway = NetworkGateway(**request.model_dump(), kind="remote")
    try:
        with SessionLocal.begin() as session:
            session.add(gateway)
            session.flush()
            session.expunge(gateway)
    except IntegrityError as exc:
        audit_event(user, "network.gateway.create", "failure", request.id)
        raise HTTPException(409, "Mã gateway đã tồn tại.") from exc
    audit_event(user, "network.gateway.create", "success", request.id)
    return gateway_view(gateway, await observe_status(), datetime.now(timezone.utc))


@router.get("/status", response_model=NetworkStatus)
async def status(user: AuthUser = Depends(require_user)):
    async with session_lock:
        result = await observe_status()
        record_session(result)
        return result


@router.get("/metrics", response_model=GatewayMetrics)
async def metrics(user: AuthUser = Depends(require_user)):
    return await read_metrics()


@router.get("/sessions", response_model=list[SessionView])
def sessions(user: AuthUser = Depends(require_user)):
    with SessionLocal() as session:
        records = session.scalars(select(NetworkSession).order_by(NetworkSession.started_at.desc()).limit(100))
        return [SessionView(
            id=record.id,
            gateway_id=record.gateway_id,
            started_at=record.started_at.replace(tzinfo=timezone.utc),
            ended_at=record.ended_at.replace(tzinfo=timezone.utc) if record.ended_at else None,
            state=record.state,
        ) for record in records]


@router.get("/monitoring/history", response_model=list[MonitoringSnapshot])
def monitoring_history(limit: int = Query(default=100, ge=1, le=MONITOR_HISTORY_LIMIT), user: AuthUser = Depends(require_user)):
    with SessionLocal() as session:
        records = session.scalars(select(NetworkMonitoringSnapshot).order_by(
            NetworkMonitoringSnapshot.id.desc()).limit(limit))
        return [MonitoringSnapshot(
            state=record.state,
            gateway_id=record.gateway_id,
            observed_at=record.observed_at.replace(tzinfo=timezone.utc),
            metrics=GatewayMetrics.model_validate(record.metrics),
        ) for record in records]


@router.get("/routing/recommend", response_model=RoutingRecommendation)
async def recommend_default(region: str | None = None, user: AuthUser = Depends(require_user)):
    try:
        request = RecommendationRequest(region=region)
    except ValidationError as exc:
        raise HTTPException(422, "Mã khu vực không hợp lệ.") from exc
    return recommend(inventory_views(await observe_status()), request)


@router.post("/routing/recommend", response_model=RoutingRecommendation)
async def recommend_custom(request: RecommendationRequest, user: AuthUser = Depends(require_user)):
    return recommend(inventory_views(await observe_status()), request)


async def connect_gateway(request: ConnectRequest, user: AuthUser, reconnect: bool) -> NetworkStatus:
    operation = "network.reconnect" if reconnect else "network.connect"
    gateway_id = request.gateway_id
    try:
        async with session_lock:
            observed = await observe_status()
            if reconnect and gateway_id is None and request.region is None and observed.gateway_id:
                request = ConnectRequest(gateway_id=observed.gateway_id)
            gateway_id = check_gateway(observed, request)
            if observed.state == "connected" and not reconnect:
                if observed.gateway_id != gateway_id:
                    raise HTTPException(409, "Hãy dùng chức năng kết nối lại để đổi gateway đang hoạt động.")
                record_session(observed)
                audit_event(user, operation, "success", gateway_id)
                return observed
            if observed.state == "connecting":
                raise HTTPException(409, "VPN agent đang xử lý kết nối. Hãy thử lại.")
            action = "/reconnect" if reconnect else "/connect"
            result = await apply_agent_action(action, {"gateway_id": gateway_id})
            if result.state != "connected" or result.gateway_id != gateway_id:
                raise AgentError(result.reason or "VPN agent chưa xác nhận tunnel đã kết nối.")
    except HTTPException:
        audit_event(user, operation, "failure", gateway_id)
        raise
    except AgentError as exc:
        audit_event(user, operation, "failure", gateway_id)
        raise HTTPException(503, str(exc)) from exc

    audit_event(user, operation, "success", gateway_id)
    return result


@router.post("/connect", response_model=NetworkStatus)
async def connect(request: ConnectRequest, user: AuthUser = Depends(require_operator)):
    return await connect_gateway(request, user, reconnect=False)


@router.post("/reconnect", response_model=NetworkStatus)
async def reconnect(request: ConnectRequest, user: AuthUser = Depends(require_operator)):
    return await connect_gateway(request, user, reconnect=True)


@router.post("/disconnect", response_model=NetworkStatus)
async def disconnect(user: AuthUser = Depends(require_operator)):
    try:
        async with session_lock:
            result = await apply_agent_action("/disconnect")
            if result.state != "disconnected":
                raise AgentError(result.reason or "VPN agent chưa xác nhận đã ngắt kết nối.")
    except AgentError as exc:
        audit_event(user, "network.disconnect", "failure")
        raise HTTPException(503, str(exc)) from exc
    audit_event(user, "network.disconnect", "success")
    return result


def verify_location(state: str | None, gateway_id: str | None, observation: dict | None, requested: bool) -> dict:
    if gateway_id == LAB_ID:
        return {"status": "unknown", "detail": "Gateway Docker lab dùng đường ra Internet của máy chủ và không được gắn quốc gia đích."}
    if state != "connected" or gateway_id is None:
        return {"status": "unknown", "detail": "Chưa có kết nối VPN được xác nhận để kiểm tra vị trí."}

    with SessionLocal() as session:
        gateway = session.get(NetworkGateway, gateway_id)
        expected = gateway.country_code if gateway else None
    if not expected:
        return {"status": "unknown", "detail": "Gateway chưa có mã quốc gia đích trong danh mục."}

    observed = observation.get("country_code") if requested and observation and observation.get("status") == "observed" else None
    if not isinstance(observed, str) or not re.fullmatch(r"[A-Za-z]{2}", observed):
        return {
            "status": "unknown", "expected_country_code": expected, "observed_country_code": None,
            "detail": "Chưa có kết quả tra cứu quốc gia Public IP qua VPN.",
        }
    observed = observed.upper()
    matches = observed == expected
    return {
        "status": "pass" if matches else "fail",
        "expected_country_code": expected, "observed_country_code": observed,
        "detail": f"Mã quốc gia của Public IP quan sát được ({observed}) "
                  f"{'khớp' if matches else 'không khớp'} với quốc gia đích của gateway ({expected}).",
    }


@router.get("/security/verify", response_model=SecurityVerification)
async def security_verify(response: Response, public_ip: bool = False, user: AuthUser = Depends(require_operator)):
    response.headers["Cache-Control"] = "no-store"
    try:
        payload = await agent_request("GET", "/verify", params={"public_ip": str(public_ip).lower()})
        checks = {
            key: payload[key]
            for key in ("route", "tunnel_probe", "ipv6", "dns", "public_ip", "kill_switch", "webrtc")
            if isinstance(payload.get(key), dict)
        }
        if not isinstance(checks.get("route"), dict) or payload.get("checked_at") is None:
            raise AgentError("Thiếu bằng chứng kiểm tra từ VPN agent.")
        gateway_id = valid_gateway_id(payload.get("gateway_id"))
        checks["location"] = verify_location(payload.get("state"), gateway_id, checks.get("public_ip"), public_ip)
        result = SecurityVerification(
            available=True,
            gateway_id=gateway_id,
            checked_at=payload.get("checked_at"),
            handshake_at=payload.get("handshake_at"),
            checks=checks,
            scope=payload.get("scope"),
        )
    except (AgentError, ValidationError, ValueError, TypeError):
        audit_event(user, "network.security.verify", "failure")
        return SecurityVerification(
            available=False, reason="Không nhận được bằng chứng kiểm tra từ VPN agent.",
        )

    audit_event(user, "network.security.verify", "success", result.gateway_id)
    return result


def parse_recovery(payload: dict) -> RecoveryStatus:
    try:
        result = RecoveryStatus.model_validate({**payload, "available": True})
        if result.enabled is None or result.attempts is None:
            raise ValueError("missing recovery status")
        return result
    except (ValidationError, ValueError) as exc:
        raise AgentError("VPN agent trả về chính sách khôi phục không hợp lệ.") from exc


@router.get("/recovery", response_model=RecoveryStatus)
async def read_recovery(user: AuthUser = Depends(require_user)):
    try:
        return parse_recovery(await agent_request("GET", "/recovery"))
    except AgentError as exc:
        return RecoveryStatus(available=False, reason=str(exc))


@router.post("/recovery", response_model=RecoveryStatus)
async def update_recovery(request: RecoveryRequest, user: AuthUser = Depends(require_operator)):
    action = "network.recovery.enable" if request.enabled else "network.recovery.disable"
    try:
        async with session_lock:
            result = parse_recovery(await agent_request("POST", "/recovery", request.model_dump()))
            if result.enabled != request.enabled:
                raise AgentError("VPN agent chưa xác nhận chính sách khôi phục.")
    except AgentError as exc:
        audit_event(user, action, "failure")
        raise HTTPException(503, str(exc)) from exc
    audit_event(user, action, "success")
    return result

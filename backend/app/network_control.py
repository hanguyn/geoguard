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
from .network_control_models import (
    NetworkBenchmark, NetworkFailoverEvent, NetworkGateway, NetworkGatewayMonitoringSnapshot, NetworkMonitoringSnapshot,
    NetworkRecoveryPolicy, NetworkSession,
)
from .network_control_schemas import (
    AgentStatus,
    BenchmarkMeasurement,
    BenchmarkRequest,
    BenchmarkResult,
    ConnectRequest,
    FailoverEvent,
    GatewayMetrics,
    GatewayMonitoringSnapshot,
    GatewayRegistration,
    GatewayView,
    LAB_IDS,
    LabOutageRequest,
    LabOutageStatus,
    LabRestoreRequest,
    MonitoringSnapshot,
    NetworkStatus,
    RecommendationRequest,
    RecoveryRequest,
    RecoveryStatus,
    RoutingCandidate,
    RoutingRecommendation,
    RoutingWeights,
    SecurityVerification,
    valid_gateway_id,
    SessionView,
)

router = APIRouter(prefix="/api/network", tags=["Network"])
logger = logging.getLogger(__name__)
session_lock = asyncio.Lock()
benchmark_lock = asyncio.Lock()
METRIC_TTL = timedelta(seconds=60)
MONITOR_INTERVAL_SECONDS = 5
MONITOR_HISTORY_LIMIT = 720
BENCHMARK_HISTORY_LIMIT = 200
SCORE_MAX = 1000
RECOVERY_ATTEMPT_LIMIT = 3
RECOVERY_BACKOFF_SECONDS = 5
RECOVERY_POLICY_ID = 1

LAB_GATEWAYS = [
    {
        "id": gateway_id,
        "label": f"Docker lab · WireGuard {index:02d}",
        "region": "LAB",
        "city": "Docker local",
        "kind": "lab",
        "country_code": None,
        "latitude": None,
        "longitude": None,
        "endpoint": None,
        "public_key": None,
    }
    for index, gateway_id in enumerate(LAB_IDS, 1)
]

class AgentError(Exception):
    pass


class AgentConflict(AgentError):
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
            timeout=httpx.Timeout(30.0 if path == "/benchmark" else 20.0, connect=3.0),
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
        if exc.response.status_code == 409:
            raise AgentConflict("VPN agent đang bận hoặc gateway đã thay đổi.") from exc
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


async def read_gateway_metrics(configured_gateway_ids: list[str]) -> list[GatewayMetrics]:
    try:
        payload = await agent_request("GET", "/gateways/metrics")
        raw_metrics = payload.get("gateways")
        if not isinstance(raw_metrics, list):
            return []
        measurements = {}
        for raw in raw_metrics:
            try:
                measured = GatewayMetrics.model_validate(raw)
                gateway_id = valid_gateway_id(measured.gateway_id)
            except (ValidationError, ValueError):
                continue
            if gateway_id in configured_gateway_ids:
                measurements[gateway_id] = measured
        return list(measurements.values())
    except AgentError:
        return []


async def to_network_status(status: AgentStatus) -> NetworkStatus:
    metrics, gateway_metrics = await asyncio.gather(
        read_metrics(), read_gateway_metrics(status.configured_gateway_ids),
    )
    # Old one-peer agents lack the discovery endpoint. Do not substitute a
    # single active-tunnel observation into a multi-peer ranking.
    if not gateway_metrics and len(status.configured_gateway_ids) == 1:
        if metrics.gateway_id == status.configured_gateway_ids[0]:
            gateway_metrics = [metrics]
    return NetworkStatus(
        available=True,
        state=status.state,
        gateway_id=status.gateway_id,
        configured_gateway_ids=status.configured_gateway_ids,
        handshake_at=status.handshake_at,
        rx_bytes=status.rx_bytes,
        tx_bytes=status.tx_bytes,
        metrics=metrics,
        gateway_metrics=gateway_metrics,
        reason=status.error or None,
        scope=status.scope,
        checks=status.checks,
    )


async def observe_status() -> NetworkStatus:
    try:
        status = parse_status(await agent_request("GET", "/status"))
    except AgentError as exc:
        return NetworkStatus(available=False, state="unavailable", reason=str(exc))
    return await to_network_status(status)


def list_inventory() -> list[NetworkGateway]:
    # Reserve Docker IDs and preserve any previously registered remote plan by
    # moving its inventory record to a deterministic unused ID. The initial
    # INSERT acquires the SQLite write lock before checking for a collision.
    with SessionLocal.begin() as session:
        for entry in LAB_GATEWAYS:
            statement = insert(NetworkGateway).values(**entry).on_conflict_do_nothing()
            session.execute(statement)
            gateway = session.get(NetworkGateway, entry["id"])
            if gateway.kind == "lab":
                continue
            base = f"{gateway.id}-remote"
            alias = base
            index = 2
            while session.get(NetworkGateway, alias) is not None:
                alias = f"{base}-{index}"
                index += 1
            gateway.id = alias
            session.flush()
            session.execute(statement)
    with SessionLocal() as session:
        return list(session.scalars(select(NetworkGateway).order_by(NetworkGateway.id)))


def gateway_view(gateway: NetworkGateway, status: NetworkStatus, now: datetime) -> GatewayView:
    metrics = next((item for item in status.gateway_metrics if item.gateway_id == gateway.id), GatewayMetrics())
    if gateway.id not in status.configured_gateway_ids:
        health = "unavailable" if gateway.kind == "lab" else "planned"
        reason = "Gateway lab chưa được agent xác nhận cấu hình." if health == "unavailable" else "Gateway chưa được cung cấp cho VPN agent."
    elif not status.available:
        health, reason = "unavailable", "Chưa nhận được trạng thái từ VPN agent."
    elif metrics.monitored_at is None:
        health, reason = "unavailable", "Chưa có phép đo tình trạng gateway."
    elif not -timedelta(seconds=5) <= now - metrics.monitored_at <= METRIC_TTL:
        health, reason = "stale", "Số liệu gateway đã cũ hoặc có thời gian không hợp lệ."
    elif metrics.healthy is False or (metrics.packet_loss_pct is not None and metrics.packet_loss_pct >= 100):
        health, reason = "unhealthy", "Phép đo mới nhất cho thấy gateway không phản hồi bình thường."
    elif metrics.latency_ms is None and metrics.packet_loss_pct is None:
        health, reason = "unavailable", "Chưa có phép đo tình trạng gateway."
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


def check_gateway(status: NetworkStatus, request: ConnectRequest) -> GatewayView:
    if not status.available:
        raise HTTPException(503, status.reason)
    gateways = inventory_views(status)
    if request.gateway_id is not None:
        gateway = next((item for item in gateways if item.id == request.gateway_id), None)
        if gateway is None:
            raise HTTPException(404, "Gateway chưa được đăng ký.")
        if request.region is not None and gateway.region != request.region:
            raise HTTPException(409, "Gateway không thuộc khu vực đã chọn.")
        if not gateway.available:
            raise HTTPException(409, gateway.reason)
        return gateway

    selection = recommend(gateways, RecommendationRequest(region=request.region, weights=request.weights or RoutingWeights())).selected_gateway_id
    if selection is None:
        raise HTTPException(409, "Không có gateway đang hoạt động phù hợp với khu vực đã chọn.")
    return next(item for item in gateways if item.id == selection)


def record_session(status: NetworkStatus, force_new: bool = False) -> str | None:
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
            current = NetworkSession(
                id=str(uuid4()), gateway_id=status.gateway_id, started_at=now, state="connected",
            )
            session.add(current)
        return current.id if current else None


def clean_metrics(measured: GatewayMetrics, now: datetime) -> GatewayMetrics:
    if (measured.gateway_id is None or measured.monitored_at is None
            or not -timedelta(seconds=5) <= now - measured.monitored_at <= METRIC_TTL):
        return GatewayMetrics()
    return measured.model_copy(update={
        "gateway_id": valid_gateway_id(measured.gateway_id),
        "monitored_at": measured.monitored_at.astimezone(timezone.utc),
        "cpu_scope": measured.cpu_scope if measured.cpu_scope in ("agent", "gateway") else None,
        "memory_scope": measured.memory_scope if measured.memory_scope in ("agent", "gateway") else None,
        "measurement_scope": measured.measurement_scope if measured.measurement_scope == "local_lab" else None,
        "probe_kind": measured.probe_kind if measured.probe_kind in ("tunnel", "underlay") else None,
    })


def record_monitoring_snapshot(status: NetworkStatus) -> None:
    now = datetime.now(timezone.utc)
    metrics = GatewayMetrics()
    if status.available and status.metrics.gateway_id in status.configured_gateway_ids:
        metrics = clean_metrics(status.metrics, now)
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


def record_gateway_monitoring(status: NetworkStatus) -> None:
    now = datetime.now(timezone.utc)
    gateways = [item for item in inventory_views(status) if item.kind == "lab" or item.id in status.configured_gateway_ids]
    with SessionLocal.begin() as session:
        for gateway in gateways:
            data = clean_metrics(gateway.metrics, now).model_dump(mode="json", exclude_none=True)
            recent = select(NetworkGatewayMonitoringSnapshot).where(
                NetworkGatewayMonitoringSnapshot.gateway_id == gateway.id,
            ).order_by(NetworkGatewayMonitoringSnapshot.id.desc())
            last = session.scalar(recent.limit(1))
            if last and (last.state, last.metrics) == (gateway.status, data):
                continue
            session.add(NetworkGatewayMonitoringSnapshot(
                gateway_id=gateway.id, observed_at=now, state=gateway.status, metrics=data,
            ))
            session.flush()
            oldest = session.scalar(recent.offset(MONITOR_HISTORY_LIMIT).limit(1))
            if oldest is not None:
                session.execute(delete(NetworkGatewayMonitoringSnapshot).where(
                    NetworkGatewayMonitoringSnapshot.gateway_id == gateway.id,
                    NetworkGatewayMonitoringSnapshot.id <= oldest.id,
                ))


async def monitor_network() -> None:
    """Observe actual agent state independently of open browser sessions."""
    while True:
        try:
            async with session_lock:
                status = await observe_status()
                record_session(status)
                record_monitoring_snapshot(status)
                record_gateway_monitoring(status)
                await reconcile_recovery(status)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Do not persist unverified data or log sensitive agent response payloads.
            logger.warning("Network monitoring cycle failed; will retry.")
        await asyncio.sleep(MONITOR_INTERVAL_SECONDS)


async def apply_agent_action(path: str, body: dict | None = None) -> NetworkStatus:
    status = parse_status(await agent_request("POST", path, body=body))
    result = await to_network_status(status)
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


@router.get("/monitoring/gateways/history", response_model=list[GatewayMonitoringSnapshot])
def gateway_monitoring_history(
    limit: int = Query(default=100, ge=1, le=MONITOR_HISTORY_LIMIT),
    user: AuthUser = Depends(require_user),
):
    with SessionLocal() as session:
        records = session.scalars(select(NetworkGatewayMonitoringSnapshot).order_by(
            NetworkGatewayMonitoringSnapshot.id.desc()).limit(limit))
        return [GatewayMonitoringSnapshot(
            state=record.state, gateway_id=record.gateway_id,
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
                request = request.model_copy(update={"gateway_id": observed.gateway_id})
            weights = request.weights or (stored_weights() if reconnect else RoutingWeights())
            request = request.model_copy(update={"weights": weights})
            gateway = check_gateway(observed, request)
            gateway_id = gateway.id
            if observed.state == "connected" and not reconnect:
                if observed.gateway_id != gateway_id:
                    raise HTTPException(409, "Hãy dùng chức năng kết nối lại để đổi gateway đang hoạt động.")
                record_session(observed)
                remember_connection(gateway, weights, reset_attempts=False)
                audit_event(user, operation, "success", gateway_id)
                return observed
            if observed.state == "connecting":
                raise HTTPException(409, "VPN agent đang xử lý kết nối. Hãy thử lại.")
            # An explicitly initiated switch has priority over automatic recovery.
            # A failed manual request must not arm a new automatic session.
            suspend_recovery("Người dùng bắt đầu thao tác kết nối mới.", disable=False)
            action = "/reconnect" if reconnect else "/connect"
            result = await apply_agent_action(action, {"gateway_id": gateway_id})
            if result.state != "connected" or result.gateway_id != gateway_id:
                raise AgentError(result.reason or "VPN agent chưa xác nhận tunnel đã kết nối.")
            remember_connection(gateway, weights, reset_attempts=True)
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
            suspend_recovery("Người dùng ngắt kết nối.", disable=True)
            result = await apply_agent_action("/disconnect")
            if result.state != "disconnected":
                raise AgentError(result.reason or "VPN agent chưa xác nhận đã ngắt kết nối.")
    except AgentError as exc:
        audit_event(user, "network.disconnect", "failure")
        raise HTTPException(503, str(exc)) from exc
    audit_event(user, "network.disconnect", "success")
    return result


def verify_location(state: str | None, gateway_id: str | None, observation: dict | None, requested: bool) -> dict:
    if gateway_id in LAB_IDS:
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


def utc_datetime(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def benchmark_history(limit: int) -> list[BenchmarkResult]:
    with SessionLocal() as session:
        records = session.scalars(select(NetworkBenchmark).order_by(NetworkBenchmark.id.desc()).limit(limit))
        return [BenchmarkResult(
            id=record.id,
            gateway_id=record.gateway_id,
            measured_at=utc_datetime(record.measured_at),
            upload_mbps=record.upload_mbps,
            download_mbps=record.download_mbps,
            duration_ms=record.duration_ms,
            upload_retransmits=record.upload_retransmits,
            download_retransmits=record.download_retransmits,
        ) for record in records]


@router.get("/benchmarks", response_model=list[BenchmarkResult])
def list_benchmarks(
    response: Response,
    limit: int = Query(default=100, ge=1, le=BENCHMARK_HISTORY_LIMIT),
    user: AuthUser = Depends(require_user),
):
    response.headers["Cache-Control"] = "no-store"
    return benchmark_history(limit)


def require_lab_tunnel(status: NetworkStatus, expected_gateway: str | None) -> str:
    if not status.available:
        raise HTTPException(503, status.reason)
    if (status.state != "connected" or status.gateway_id not in LAB_IDS or not status.handshake_at
            or status.checks.get("kill_switch_active") is not True
            or status.checks.get("interface_exists") is not True):
        raise HTTPException(409, "Cần kết nối WireGuard đang hoạt động và bật kill switch trong Docker Lab.")
    if expected_gateway is not None and status.gateway_id != expected_gateway:
        raise HTTPException(409, "Gateway đang hoạt động đã thay đổi. Hãy chọn lại trước khi tiếp tục.")
    return status.gateway_id


async def active_benchmark_session(expected_gateway: str | None) -> tuple[str, str]:
    status = await observe_status()
    session_id = record_session(status)
    gateway_id = require_lab_tunnel(status, expected_gateway)
    if session_id is None:
        raise HTTPException(409, "Không có phiên WireGuard đang hoạt động.")
    return gateway_id, session_id


def save_benchmark(measurement: BenchmarkMeasurement) -> BenchmarkResult:
    with SessionLocal.begin() as session:
        record = NetworkBenchmark(**measurement.model_dump())
        session.add(record)
        session.flush()
        result = BenchmarkResult(id=record.id, **measurement.model_dump())
        cutoff = session.scalar(select(NetworkBenchmark.id).order_by(
            NetworkBenchmark.id.desc()).offset(BENCHMARK_HISTORY_LIMIT).limit(1))
        if cutoff is not None:
            session.execute(delete(NetworkBenchmark).where(NetworkBenchmark.id <= cutoff))
        return result


@router.post("/benchmark", response_model=BenchmarkResult, status_code=201)
async def run_benchmark(
    response: Response,
    request: BenchmarkRequest | None = None,
    user: AuthUser = Depends(require_operator),
):
    response.headers["Cache-Control"] = "no-store"
    gateway_id = None
    try:
        if benchmark_lock.locked():
            raise HTTPException(409, "Một phép đo iPerf3 đang chạy. Hãy đợi phép đo hoàn tất.")
        async with benchmark_lock:
            async with session_lock:
                gateway_id, session_id = await active_benchmark_session(request.gateway_id if request else None)
            # Keep monitoring and explicit disconnect available during the transfer.
            # The agent serializes peer changes; only persist a still-current session.
            started_at = datetime.now(timezone.utc)
            payload = await agent_request("POST", "/benchmark", {"gateway_id": gateway_id})
            measurement = BenchmarkMeasurement.model_validate(payload)
            measured_at = utc_datetime(measurement.measured_at)
            if (measurement.gateway_id != gateway_id or measured_at < started_at - timedelta(seconds=5)
                    or measured_at > datetime.now(timezone.utc) + timedelta(seconds=5)):
                raise HTTPException(502, "Kết quả iPerf3 sai gateway hoặc thời gian đo không hợp lệ.")
            async with session_lock:
                _, confirmed_id = await active_benchmark_session(gateway_id)
                if confirmed_id != session_id:
                    raise HTTPException(409, "Phiên WireGuard đã thay đổi trong lúc đo iPerf3.")
                result = save_benchmark(measurement.model_copy(update={"measured_at": measured_at}))
    except (AgentError, HTTPException, ValidationError) as exc:
        audit_event(user, "network.benchmark", "failure", gateway_id)
        if isinstance(exc, HTTPException):
            raise
        if isinstance(exc, ValidationError):
            raise HTTPException(502, "VPN agent trả về dữ liệu iPerf3 không hợp lệ.") from exc
        raise HTTPException(409 if isinstance(exc, AgentConflict) else 503, str(exc)) from exc

    audit_event(user, "network.benchmark", "success", gateway_id)
    return result


def recovery_policy(session) -> NetworkRecoveryPolicy:
    policy = session.get(NetworkRecoveryPolicy, RECOVERY_POLICY_ID)
    if policy is not None:
        return policy
    session.execute(insert(NetworkRecoveryPolicy).values(
        id=RECOVERY_POLICY_ID, enabled=False, weights=RoutingWeights().model_dump(),
        attempts=0, consecutive_failures=0,
    ).on_conflict_do_nothing())
    return session.get(NetworkRecoveryPolicy, RECOVERY_POLICY_ID)


def stored_weights() -> RoutingWeights:
    with SessionLocal.begin() as session:
        return RoutingWeights.model_validate(recovery_policy(session).weights)


def reset_retry(policy: NetworkRecoveryPolicy, reset_attempts: bool = True) -> None:
    policy.consecutive_failures = 0
    policy.next_attempt_at = None
    policy.no_candidate_at = None
    if reset_attempts:
        policy.attempts = 0
        policy.last_attempt_at = None


def finish_event(event: NetworkFailoverEvent, outcome: str, reason: str, now: datetime) -> None:
    event.finished_at = now
    event.duration_ms = max(0, round((now - utc_datetime(event.started_at)).total_seconds() * 1000))
    event.outcome = outcome
    event.reason = reason


def pending_event(session) -> NetworkFailoverEvent | None:
    return session.scalar(select(NetworkFailoverEvent).where(
        NetworkFailoverEvent.outcome == "pending",
    ).order_by(NetworkFailoverEvent.started_at.desc()).limit(1))


def suspend_recovery(reason: str, disable: bool) -> None:
    with SessionLocal.begin() as session:
        policy = recovery_policy(session)
        if disable:
            policy.enabled = False
        policy.gateway_id = None
        policy.region = None
        reset_retry(policy, reset_attempts=False)
        pending = pending_event(session)
        if pending:
            finish_event(pending, "interrupted", reason, datetime.now(timezone.utc))


def remember_connection(gateway: GatewayView, weights: RoutingWeights, reset_attempts: bool) -> None:
    with SessionLocal.begin() as session:
        policy = recovery_policy(session)
        if reset_attempts or policy.gateway_id != gateway.id:
            reset_retry(policy)
        policy.gateway_id = gateway.id
        policy.region = gateway.region
        policy.weights = weights.model_dump()


def event_view(record: NetworkFailoverEvent | None) -> FailoverEvent | None:
    if record is None:
        return None
    return FailoverEvent(
        id=record.id, source_gateway_id=record.source_gateway_id, target_gateway_id=record.target_gateway_id,
        started_at=utc_datetime(record.started_at),
        finished_at=utc_datetime(record.finished_at) if record.finished_at else None,
        duration_ms=record.duration_ms, outcome=record.outcome, reason=record.reason,
    )


def recovery_status() -> RecoveryStatus:
    with SessionLocal.begin() as session:
        policy = recovery_policy(session)
        last = session.scalar(select(NetworkFailoverEvent).order_by(NetworkFailoverEvent.started_at.desc()).limit(1))
        reason = None
        if policy.enabled and policy.gateway_id is None:
            reason = "Chờ phiên WireGuard được xác nhận trước khi tự động khôi phục."
        elif policy.enabled and policy.consecutive_failures >= RECOVERY_ATTEMPT_LIMIT:
            reason = "Đã hết số lần thử. Hãy kết nối thủ công hoặc bật lại tự động khôi phục."
        return RecoveryStatus(
            available=True, enabled=policy.enabled, armed=policy.enabled and policy.gateway_id is not None,
            attempts=policy.attempts, last_attempt_at=utc_datetime(policy.last_attempt_at) if policy.last_attempt_at else None,
            weights=RoutingWeights.model_validate(policy.weights), region=policy.region,
            last_event=event_view(last), reason=reason,
        )


def reconcile_pending_event(status: NetworkStatus) -> bool:
    """Resolve one persisted attempt from authoritative agent state, including after restart."""
    if not status.available or status.state == "connecting":
        return False
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as session:
        event = pending_event(session)
        if event is None:
            return False
        policy = recovery_policy(session)
        if status.state == "connected" and status.gateway_id == event.target_gateway_id:
            finish_event(event, "success", "Agent xác nhận tunnel đã kết nối với gateway đích.", now)
            policy.gateway_id = status.gateway_id
            reset_retry(policy, reset_attempts=False)
            # Avoid immediately switching again after a successful recovery.
            policy.next_attempt_at = now + timedelta(seconds=RECOVERY_BACKOFF_SECONDS)
        elif status.state == "error" and status.gateway_id in (event.source_gateway_id, event.target_gateway_id):
            finish_event(event, "failure", "Agent chưa xác nhận tunnel đã khôi phục.", now)
            policy.gateway_id = status.gateway_id
            policy.next_attempt_at = now + timedelta(
                seconds=RECOVERY_BACKOFF_SECONDS * 2 ** max(0, policy.consecutive_failures - 1),
            )
        else:
            finish_event(event, "interrupted", "Trạng thái agent thay đổi ngoài lần khôi phục đang theo dõi.", now)
            policy.enabled = False
            policy.gateway_id = None
            policy.region = None
            reset_retry(policy, reset_attempts=False)
        return True


async def reconcile_recovery(status: NetworkStatus) -> None:
    """Select a healthy standby without bypassing the agent's kill switch.

    Called only while holding session_lock, so manual commands and the monitor
    cannot initiate overlapping actions. Persist intent before the agent call.
    """
    if not status.available or status.state == "connecting":
        return
    reconcile_pending_event(status)
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as session:
        policy = recovery_policy(session)
        if policy.gateway_id is not None and (status.state == "disconnected" or status.gateway_id != policy.gateway_id):
            # The agent restarted or an external command changed its connection.
            # Never silently arm a different session using a previous opt-in.
            policy.enabled = False
            policy.gateway_id = None
            policy.region = None
            reset_retry(policy, reset_attempts=False)
            return
        if (not policy.enabled or policy.gateway_id is None or status.state != "error"
                or status.checks.get("kill_switch_active") is not True
                or policy.consecutive_failures >= RECOVERY_ATTEMPT_LIMIT
                or (policy.next_attempt_at and utc_datetime(policy.next_attempt_at) > now)):
            return
        failed_id = policy.gateway_id
        recommendation = RecommendationRequest(region=policy.region, weights=RoutingWeights.model_validate(policy.weights))

    ranking = recommend(inventory_views(status), recommendation)
    # Prefer a different viable peer. Only reconnect the failed peer if it is
    # measured healthy and no eligible standby exists in the selected region.
    eligible = [item.gateway_id for item in ranking.candidates if item.eligible]
    target_id = next((gateway_id for gateway_id in eligible if gateway_id != failed_id), None)
    if target_id is None and failed_id in eligible:
        target_id = failed_id

    with SessionLocal.begin() as session:
        policy = recovery_policy(session)
        if target_id is None:
            if policy.no_candidate_at is None:
                policy.no_candidate_at = now
                session.add(NetworkFailoverEvent(
                    id=str(uuid4()), source_gateway_id=failed_id, target_gateway_id=None,
                    started_at=now, finished_at=now, duration_ms=0, outcome="no_candidate",
                    reason="Chưa có gateway phù hợp với số liệu mới. Agent đang giữ kill switch.",
                ))
            return
        policy.no_candidate_at = None
        policy.attempts += 1
        policy.consecutive_failures += 1
        policy.last_attempt_at = now
        policy.next_attempt_at = now + timedelta(
            seconds=RECOVERY_BACKOFF_SECONDS * 2 ** (policy.consecutive_failures - 1),
        )
        session.add(NetworkFailoverEvent(
            id=str(uuid4()), source_gateway_id=failed_id, target_gateway_id=target_id,
            started_at=now, outcome="pending",
            reason="Chọn gateway theo trọng số và phép đo hiện có để khôi phục tunnel.",
        ))

    try:
        result = await apply_agent_action("/reconnect", {"gateway_id": target_id})
    except AgentError:
        # The request may have reached the agent. Retain the pending event until
        # the next authoritative status rather than guessing the outcome.
        return
    reconcile_pending_event(result)


@router.get("/failover/events", response_model=list[FailoverEvent])
def failover_events(limit: int = Query(default=100, ge=1, le=720), user: AuthUser = Depends(require_user)):
    with SessionLocal() as session:
        records = session.scalars(select(NetworkFailoverEvent).order_by(
            NetworkFailoverEvent.started_at.desc()).limit(limit))
        return [event_view(record) for record in records]


@router.get("/recovery", response_model=RecoveryStatus)
async def read_recovery(user: AuthUser = Depends(require_user)):
    # The policy is owned by the Control Plane, so it remains visible when the
    # agent is unreachable. No agent request can implicitly change this opt-in.
    return recovery_status()


@router.post("/recovery", response_model=RecoveryStatus)
async def update_recovery(request: RecoveryRequest, user: AuthUser = Depends(require_operator)):
    action = "network.recovery.enable" if request.enabled else "network.recovery.disable"
    async with session_lock:
        if request.enabled:
            status = await observe_status()
            reconcile_pending_event(status)
            connected_gateway = next((item for item in inventory_views(status) if item.id == status.gateway_id), None)
            with SessionLocal.begin() as session:
                policy = recovery_policy(session)
                if not policy.enabled or policy.consecutive_failures >= RECOVERY_ATTEMPT_LIMIT:
                    reset_retry(policy)
                if status.available and status.state == "connected" and connected_gateway is not None:
                    policy.gateway_id = connected_gateway.id
                    policy.region = connected_gateway.region
                elif status.state == "disconnected" or (status.available and policy.gateway_id != status.gateway_id):
                    policy.gateway_id = None
                    policy.region = None
                policy.enabled = True
        else:
            with SessionLocal.begin() as session:
                policy = recovery_policy(session)
                policy.enabled = False
                reset_retry(policy, reset_attempts=False)
                pending = pending_event(session)
                if pending:
                    finish_event(pending, "interrupted", "Người dùng tắt tự động khôi phục.", datetime.now(timezone.utc))
    audit_event(user, action, "success")
    return recovery_status()


async def agent_outage(method: str, path: str, body: dict | None = None) -> LabOutageStatus:
    try:
        payload = await agent_request(method, path, body)
        state = LabOutageStatus.model_validate(payload)
    except AgentConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except AgentError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(502, "VPN agent trả về trạng thái sự cố lab không hợp lệ.") from exc

    if state.active:
        now = datetime.now(timezone.utc)
        if state.started_at > now + timedelta(seconds=5) or state.expires_at <= now:
            raise HTTPException(502, "Thời gian sự cố lab không hợp lệ.")
    return state


@router.get("/lab/outage", response_model=LabOutageStatus)
async def lab_outage(response: Response, user: AuthUser = Depends(require_user)):
    response.headers["Cache-Control"] = "no-store"
    return await agent_outage("GET", "/lab/outage")


@router.post("/lab/outage", response_model=LabOutageStatus)
async def start_lab_outage(request: LabOutageRequest, response: Response, user: AuthUser = Depends(require_admin)):
    response.headers["Cache-Control"] = "no-store"
    try:
        async with session_lock:
            if benchmark_lock.locked():
                raise HTTPException(409, "Hãy đợi phép đo iPerf3 hoàn tất trước khi giả lập sự cố.")
            status = await observe_status()
            gateway_id = require_lab_tunnel(status, request.gateway_id)
            with SessionLocal.begin() as session:
                policy = recovery_policy(session)
                if (not policy.enabled or policy.gateway_id != gateway_id or policy.region != "LAB"
                        or policy.consecutive_failures >= RECOVERY_ATTEMPT_LIMIT or pending_event(session)):
                    raise HTTPException(409, "Hãy bật tự động khôi phục cho phiên kết nối hiện tại.")
            if not any(gateway.kind == "lab" and gateway.id != gateway_id and gateway.available
                       for gateway in inventory_views(status)):
                raise HTTPException(409, "Cần có ít nhất một gateway dự phòng với số đo mới và trạng thái tốt.")
            # The agent isolates only the selected peer. The ordinary monitor
            # must detect the outage and decide whether and where to reconnect.
            state = await agent_outage("POST", "/lab/outage", {"gateway_id": gateway_id})
            if not state.active or state.gateway_id != gateway_id:
                raise HTTPException(502, "VPN agent chưa xác nhận sự cố trên gateway đã chọn.")
    except HTTPException:
        audit_event(user, "network.lab.outage", "failure", request.gateway_id)
        raise
    audit_event(user, "network.lab.outage", "success", gateway_id)
    return state


@router.post("/lab/restore", response_model=LabOutageStatus)
async def restore_lab(
    request: LabRestoreRequest,
    response: Response,
    user: AuthUser = Depends(require_admin),
):
    response.headers["Cache-Control"] = "no-store"
    try:
        async with session_lock:
            state = await agent_outage("POST", "/lab/restore", {})
            if state.active:
                raise HTTPException(502, "VPN agent chưa xác nhận đã khôi phục gateway.")
    except HTTPException:
        audit_event(user, "network.lab.restore", "failure")
        raise
    audit_event(user, "network.lab.restore", "success")
    return state

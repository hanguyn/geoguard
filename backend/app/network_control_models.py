from datetime import datetime, timezone

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class NetworkGateway(Base):
    __tablename__ = "network_gateways"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    label: Mapped[str] = mapped_column(String(120))
    region: Mapped[str] = mapped_column(String(24), index=True)
    country_code: Mapped[str | None] = mapped_column(String(2))
    city: Mapped[str | None] = mapped_column(String(120))
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    endpoint: Mapped[str | None] = mapped_column(String(255))
    public_key: Mapped[str | None] = mapped_column(String(44))
    kind: Mapped[str] = mapped_column(String(12), default="remote")
    registered_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))


class NetworkSession(Base):
    __tablename__ = "network_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    gateway_id: Mapped[str] = mapped_column(String(32), index=True)
    started_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))
    ended_at: Mapped[datetime | None]
    state: Mapped[str] = mapped_column(String(16), default="connected")


class NetworkMonitoringSnapshot(Base):
    __tablename__ = "network_monitoring_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    observed_at: Mapped[datetime]
    state: Mapped[str] = mapped_column(String(16))
    gateway_id: Mapped[str | None] = mapped_column(String(32))
    metrics: Mapped[dict] = mapped_column(JSON)


class NetworkGatewayMonitoringSnapshot(Base):
    __tablename__ = "network_gateway_monitoring_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    gateway_id: Mapped[str] = mapped_column(String(32), index=True)
    observed_at: Mapped[datetime]
    state: Mapped[str] = mapped_column(String(16))
    metrics: Mapped[dict] = mapped_column(JSON)


class NetworkRecoveryPolicy(Base):
    __tablename__ = "network_recovery_policy"

    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=False)
    gateway_id: Mapped[str | None] = mapped_column(String(32))
    region: Mapped[str | None] = mapped_column(String(24))
    weights: Mapped[dict] = mapped_column(JSON)
    attempts: Mapped[int] = mapped_column(default=0)
    consecutive_failures: Mapped[int] = mapped_column(default=0)
    last_attempt_at: Mapped[datetime | None]
    next_attempt_at: Mapped[datetime | None]
    no_candidate_at: Mapped[datetime | None]


class NetworkFailoverEvent(Base):
    __tablename__ = "network_failover_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_gateway_id: Mapped[str] = mapped_column(String(32))
    target_gateway_id: Mapped[str | None] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(index=True)
    finished_at: Mapped[datetime | None]
    duration_ms: Mapped[int | None]
    outcome: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(256))


class NetworkBenchmark(Base):
    __tablename__ = "network_benchmarks"

    id: Mapped[int] = mapped_column(primary_key=True)
    gateway_id: Mapped[str] = mapped_column(String(32))
    measured_at: Mapped[datetime]
    upload_mbps: Mapped[float]
    download_mbps: Mapped[float]
    duration_ms: Mapped[int]
    upload_retransmits: Mapped[int]
    download_retransmits: Mapped[int]

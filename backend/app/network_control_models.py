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

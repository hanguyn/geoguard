from datetime import datetime, timezone

from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class TestRun(Base):
    __tablename__ = "test_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(timezone.utc)
    )
    # Kept for existing records. New evaluations store only the summary.
    device_latitude: Mapped[float | None]
    device_longitude: Mapped[float | None]
    target_latitude: Mapped[float | None]
    target_longitude: Mapped[float | None]
    accuracy_m: Mapped[float | None]
    distance_m: Mapped[float]
    status: Mapped[str]
    source_label: Mapped[str]
    geoip_warning: Mapped[str | None]
    reason: Mapped[str]

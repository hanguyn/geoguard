from datetime import datetime, timezone

from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class TestRun(Base):
    __tablename__ = "test_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(timezone.utc)
    )
    device_latitude: Mapped[float]
    device_longitude: Mapped[float]
    target_latitude: Mapped[float]
    target_longitude: Mapped[float]
    accuracy_m: Mapped[float]
    distance_m: Mapped[float]
    status: Mapped[str]
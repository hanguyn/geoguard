from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import BaseModel

from ..schemas import Coordinates

router = APIRouter(prefix="/api/simulation")


class SimulationStatus(BaseModel):
    active: bool = False
    session_id: UUID | None = None
    started_at: datetime | None = None
    coordinates: Coordinates | None = None
    source: Literal["simulation", "waiting"] = "waiting"


# One shared demo session per server process. Async handlers replace the state
# without yielding, so status always reads a complete snapshot.
current_session = SimulationStatus()


@router.post("/start")
async def start(coordinates: Coordinates) -> SimulationStatus:
    global current_session
    current_session = SimulationStatus(
        active=True,
        session_id=uuid4(),
        started_at=datetime.now(timezone.utc),
        coordinates=coordinates,
        source="simulation",
    )
    return current_session


@router.post("/stop")
async def stop() -> SimulationStatus:
    global current_session
    current_session = SimulationStatus()
    return current_session


@router.get("/status")
async def status() -> SimulationStatus:
    return current_session

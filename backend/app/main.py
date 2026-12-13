from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .database import Base, SessionLocal, engine
from .models import TestRun
from .schemas import EvaluationRequest, EvaluationResult, SampleLocations
from .services.analyzer import load_samples
from .services.geocoder import router as geocoder_router
from .services.simulation import router as simulation_router
from .services.verifier import verify


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    yield


app = FastAPI(title="GeoGuard", lifespan=lifespan)
app.include_router(geocoder_router)
app.include_router(simulation_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/samples")
def samples() -> SampleLocations:
    return load_samples()


@app.post("/evaluate", response_model=EvaluationResult)
def evaluate(request: EvaluationRequest) -> EvaluationResult:
    result = verify(request)
    with SessionLocal.begin() as session:
        session.add(
            TestRun(
                device_latitude=request.device.latitude,
                device_longitude=request.device.longitude,
                target_latitude=request.target.latitude,
                target_longitude=request.target.longitude,
                accuracy_m=request.accuracy_m,
                distance_m=result.distance_m,
                status=result.status,
            )
        )
    return result

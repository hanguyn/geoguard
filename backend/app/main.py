from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .database import SessionLocal, initialize_database
from .models import TestRun
from .results import router as results_router
from .schemas import EvaluationRequest, EvaluationResult, SampleLocations
from .services.analyzer import load_samples
from .services.geocoder import router as geocoder_router
from .services.simulation import router as simulation_router
from .services.verifier import assess


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    yield


app = FastAPI(title="GeoGuard", lifespan=lifespan)
app.include_router(geocoder_router)
app.include_router(simulation_router)
app.include_router(results_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST", "DELETE"],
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
    now = datetime.now(timezone.utc)
    result, reason = assess(request.device, request.target, request.accuracy_m, now, now)
    with SessionLocal.begin() as session:
        session.add(
            TestRun(
                created_at=now,
                accuracy_m=request.accuracy_m,
                distance_m=result.distance_m,
                status=result.status,
                source_label="Đánh giá thủ công · Không dùng GeoIP",
                reason=reason,
            )
        )
    return result

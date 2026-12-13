import csv
from datetime import datetime, timezone
from io import StringIO

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import delete, select

from .database import SessionLocal
from .models import TestRun
from .schemas import GeoIPProfileOption, TestRunResult, VerifyRequest
from .services import simulation
from .services.analyzer import geoip_profiles, geoip_warning
from .services.verifier import RADIUS_M, assess

router = APIRouter(prefix="/api")


def public_result(run: TestRun) -> TestRunResult:
    return TestRunResult(
        id=run.id,
        created_at=run.created_at.replace(tzinfo=timezone.utc),
        source_label=run.source_label,
        distance_m=run.distance_m,
        radius_m=RADIUS_M,
        accuracy_m=run.accuracy_m,
        status=run.status,
        geoip_warning=run.geoip_warning,
        reason=run.reason,
    )


@router.get("/geoip/profiles")
def list_profiles() -> list[GeoIPProfileOption]:
    return [GeoIPProfileOption(id=profile.id, label=profile.label) for profile in geoip_profiles().values()]


@router.post("/verify", status_code=201)
def verify_location(request: VerifyRequest) -> TestRunResult:
    profile = geoip_profiles().get(request.geoip_profile_id)
    if profile is None:
        raise HTTPException(422, "Hồ sơ GeoIP mẫu không hợp lệ.")

    active = simulation.current_session
    if request.session_id is not None and request.session_id != active.session_id:
        raise HTTPException(409, "Phiên mô phỏng đã thay đổi. Hãy thử đánh giá lại.")

    if active.coordinates is not None:
        device, observed_at = active.coordinates, active.started_at
        source = "Mô phỏng"
    elif request.device is not None:
        device, observed_at = request.device, request.observed_at
        source = "Thiết bị thật (trình duyệt)"
    else:
        raise HTTPException(409, "Đang chờ vị trí mới để đánh giá.")

    now = datetime.now(timezone.utc)
    evaluation, reason = assess(device, request.target, request.accuracy_m, observed_at, now)
    run = TestRun(
        created_at=now,
        distance_m=evaluation.distance_m,
        accuracy_m=request.accuracy_m,
        status=evaluation.status,
        source_label=f"{source} · {profile.label}",
        geoip_warning=geoip_warning(device, profile),
        reason=reason,
    )
    with SessionLocal.begin() as session:
        session.add(run)
        session.flush()
        result = public_result(run)
    return result


@router.get("/results")
def list_results() -> list[TestRunResult]:
    with SessionLocal() as session:
        return [public_result(run) for run in session.scalars(select(TestRun).order_by(TestRun.id.desc()))]


@router.delete("/results", status_code=204)
def clear_results() -> Response:
    with SessionLocal.begin() as session:
        session.execute(delete(TestRun))
    return Response(status_code=204)


@router.get("/results/export-csv")
def export_csv() -> Response:
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "Mã ca thử", "Nguồn dữ liệu có nhãn", "Thời gian", "Khoảng cách d (m)",
        "Sai số giả định a (m)", "Kết quả xét vùng", "Cảnh báo GeoIP", "Giải thích",
    ])
    for run in list_results():
        writer.writerow([
            run.id, run.source_label, run.created_at.isoformat(), run.distance_m,
            run.accuracy_m, run.status, run.geoip_warning, run.reason,
        ])
    return Response(
        content=output.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="geoguard-results.csv"'},
    )

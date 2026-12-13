from datetime import datetime

from ..schemas import Coordinates, EvaluationResult, GeofenceStatus
from .analyzer import haversine_m

RADIUS_M = 100.0
TTL_SECONDS = 60


def assess(
    device: Coordinates,
    target: Coordinates,
    accuracy_m: float | None,
    observed_at: datetime | None,
    now: datetime,
) -> tuple[EvaluationResult, str]:
    distance = haversine_m(device, target)
    accuracy = f"{accuracy_m:.3f} m" if accuracy_m is not None else "chưa nhập"
    measurements = f"d = {distance:.3f} m, a = {accuracy}, R = {RADIUS_M:g} m."
    issues = []
    if accuracy_m is None:
        issues.append("Thiếu sai số giả định a")
    if observed_at is None:
        issues.append("Thiếu thời điểm ghi nhận vị trí")
    else:
        age = (now - observed_at).total_seconds()
        if age > TTL_SECONDS:
            issues.append(f"Vị trí đã {age:.1f} giây tuổi, vượt TTL {TTL_SECONDS} giây")
        elif age < 0:
            issues.append("Thời điểm ghi nhận vị trí nằm trong tương lai")

    status: GeofenceStatus
    if issues:
        status = "Cần xác minh"
        explanation = ". ".join(issues) + "."
    else:
        assert accuracy_m is not None
        lower, upper = distance - accuracy_m, distance + accuracy_m
        if upper <= RADIUS_M:
            status = "Trong vùng"
            explanation = f"d + a = {upper:.3f} m ≤ R."
        elif lower > RADIUS_M:
            status = "Ngoài vùng"
            explanation = f"d − a = {lower:.3f} m > R."
        else:
            status = "Cần xác minh"
            explanation = f"Khoảng [d − a, d + a] = [{lower:.3f}, {upper:.3f}] m giao ranh giới R."

    return EvaluationResult(distance_m=distance, radius_m=RADIUS_M, status=status), f"{measurements} {explanation}"

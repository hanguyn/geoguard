from ..schemas import EvaluationRequest, EvaluationResult
from .analyzer import haversine_m

RADIUS_M = 100.0


def verify(request: EvaluationRequest) -> EvaluationResult:
    distance = haversine_m(request.device, request.target)
    if distance + request.accuracy_m <= RADIUS_M:
        status = "Trong vùng"
    elif distance - request.accuracy_m > RADIUS_M:
        status = "Ngoài vùng"
    else:
        status = "Cần xác minh"

    return EvaluationResult(distance_m=distance, radius_m=RADIUS_M, status=status)
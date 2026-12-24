import csv
from datetime import timezone
from io import StringIO

from fastapi import APIRouter, Depends, Response

from .network_auth import require_user
from .network_control import BENCHMARK_HISTORY_LIMIT, benchmark_history

router = APIRouter(prefix="/api/network/benchmarks", dependencies=[Depends(require_user)])


@router.get("/export-csv")
def export_benchmarks() -> Response:
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "Mã phép đo", "Gateway", "Thời gian UTC", "Upload (Mbps)", "Download (Mbps)",
        "Thời lượng (ms)", "Gửi lại upload", "Gửi lại download",
    ])
    for sample in benchmark_history(BENCHMARK_HISTORY_LIMIT):
        writer.writerow([
            sample.id, sample.gateway_id, sample.measured_at.astimezone(timezone.utc).isoformat(),
            sample.upload_mbps, sample.download_mbps, sample.duration_ms,
            sample.upload_retransmits, sample.download_retransmits,
        ])
    return Response(
        content=output.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="geoguard-iperf3.csv"',
            "Cache-Control": "no-store",
        },
    )

# GeoGuard

GeoGuard là bản demo đánh giá điểm danh theo vị trí thiết bị, bán kính 100 m và sai số đo.

## Kiến trúc

- **Frontend** dùng React, TypeScript, Vite và Leaflet để mô phỏng tọa độ, hiển thị bản đồ và gửi yêu cầu qua Axios.
- **Backend** dùng FastAPI và Pydantic để kiểm tra dữ liệu đầu vào. Dịch vụ tính khoảng cách Haversine theo mét và phân loại dựa trên khoảng sai số.
- **SQLite** lưu các lần đánh giá trong bảng `test_runs` thông qua SQLAlchemy. Tệp `backend/geoguard.db` được tạo lúc khởi động.
- Mô-đun tra địa chỉ Nominatim và đối chiếu GeoIP mẫu nằm trong `backend/app/services/`.

## Chạy cục bộ trên Windows

Cần Python 3.10+ và Node.js 20.19+ hoặc 22.12+.

Từ thư mục gốc, mở PowerShell cho backend.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
```

Kiểm tra [`/health`](http://127.0.0.1:8000/health) để nhận `{"status":"ok"}`. Giao diện [OpenAPI](http://127.0.0.1:8000/docs) mô tả `POST /evaluate`.

Mở PowerShell thứ hai cho frontend.

```powershell
cd frontend
npm ci
npm run dev -- --strictPort
```

Mở [GeoGuard](http://localhost:5173) và trả lời yêu cầu quyền vị trí. Nếu không lấy được GPS, bạn có thể nhập tọa độ thiết bị hoặc chọn một mẫu có nhãn.

Chọn tâm ở tab **Vùng kiểm thử** và điểm mô phỏng ở tab **Mô phỏng & Điểm danh** bằng tìm địa chỉ, bản đồ hoặc nhập tọa độ. Thanh công cụ trên bản đồ cho phép chọn loại điểm cần đặt. Bấm **Bắt đầu mô phỏng** ở chân sidebar, rồi xem nguồn tọa độ và khoảng cách trong thẻ **Điểm danh thử nghiệm**. Khi dừng phiên, trang dùng vị trí thực tế từ trình duyệt nếu có, hoặc hiển thị **Đang chờ vị trí mới...**.

API phiên mô phỏng cung cấp `POST /api/simulation/start`, `POST /api/simulation/stop` và `GET /api/simulation/status`. Backend chạy một phiên demo chung trong bộ nhớ của một tiến trình. Phiên kết thúc khi tiến trình khởi động lại. Tọa độ GPS dùng để hiển thị khi chờ phiên được lấy trực tiếp từ trình duyệt.

Bản đồ nền cần kết nối đến máy chủ ô bản đồ CARTO Positron. API cung cấp mẫu qua `GET /api/samples` và tra địa chỉ Việt Nam qua `GET /api/geocode?q=...`.

## Lộ trình 4 tuần

| Tuần | Nội dung |
| --- | --- |
| 1 | Dựng backend, frontend, SQLite và dữ liệu mẫu. |
| 2 | Hoàn thiện chọn vị trí, vòng đời phiên mô phỏng và trang điểm danh thử nghiệm. |
| 3 | Hoàn thiện tra địa chỉ và tín hiệu GeoIP. |
| 4 | Chạy nghiệm thu, rà soát xử lý lỗi và cập nhật hướng dẫn demo. |

Xem [8 ca kiểm thử nghiệm thu](docs/test_cases.md).

# GeoGuard

GeoGuard là bản demo đánh giá điểm danh theo vị trí thiết bị, bán kính 100 m và sai số đo. Mẫu gồm điểm thiết bị Hà Nội và điểm đích 139 Cao Đạt, Q5, TP.HCM.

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

Mở [GeoGuard](http://localhost:5173). Chọn **Dùng vị trí GPS** nếu muốn dùng vị trí trình duyệt. Mẫu thiết bị mặc định là Hà Nội.

Tìm địa chỉ để đưa ghim đến một kết quả Nominatim. Bạn cũng có thể bấm lên bản đồ, kéo ghim hoặc nhập tọa độ. Chọn **Xác nhận tâm vùng** để cập nhật vòng 100 m và dùng tâm mới khi đánh giá.

Bản đồ nền cần kết nối đến máy chủ ô bản đồ OpenStreetMap. API cung cấp mẫu qua `GET /api/samples` và tra địa chỉ Việt Nam qua `GET /api/geocode?q=...`.

## Lộ trình 4 tuần

| Tuần | Nội dung |
| --- | --- |
| 1 | Dựng backend, frontend, SQLite và dữ liệu mẫu. |
| 2 | Hoàn thiện bản đồ, kịch bản mô phỏng và luồng quyền vị trí. |
| 3 | Hoàn thiện tra địa chỉ, tín hiệu GeoIP và quản lý phiên theo dõi. |
| 4 | Chạy nghiệm thu, rà soát xử lý lỗi và cập nhật hướng dẫn demo. |

Xem [8 ca kiểm thử nghiệm thu](docs/test_cases.md).

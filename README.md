# GeoGuard

GeoGuard gồm công cụ phân tích vị trí, đánh giá điểm danh theo bán kính 100 m và Network Lab sử dụng WireGuard để thực hành kết nối mạng, định tuyến, kiểm chứng bảo mật và giám sát.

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

Trên tab **Kiểm thử**, chọn tâm vùng bằng bản đồ, vị trí gốc hoặc nút **Tâm mẫu TP.HCM**. Chọn một ca mô phỏng 30 m, 95 m hoặc 180 m tính từ tâm, hoặc đặt điểm tùy ý. Chỉnh a và GeoIP nếu cần rồi bấm **Chạy & đánh giá** ở chân sidebar. Nút này tạo phiên mới và lưu kết quả trong một thao tác.

Để thử TTL, chọn **Chỉ bắt đầu phiên**, chờ trên 60 giây rồi chọn **Chỉ đánh giá vị trí hiện tại**. Để thử thiếu a, để trống ô sai số trước khi chạy. Tab **Lịch sử** hiển thị các kết quả và xuất CSV. Khi dừng phiên, trang dùng vị trí trình duyệt nếu có, hoặc hiển thị **Đang chờ vị trí mới...**.

API phiên mô phỏng cung cấp `POST /api/simulation/start`, `POST /api/simulation/stop` và `GET /api/simulation/status`. Backend chạy một phiên demo chung trong bộ nhớ của một tiến trình. Phiên kết thúc khi tiến trình khởi động lại. Tọa độ GPS dùng để hiển thị khi chờ phiên được lấy trực tiếp từ trình duyệt.

Bản đồ mặc định dùng OpenStreetMap. Để dùng CARTO Positron, đặt `VITE_CARTO_BASEMAP_KEY` trong `frontend/.env.local` rồi khởi động lại Vite. Dùng khóa dành cho trình duyệt vì khóa sẽ xuất hiện trong các yêu cầu tile.

Vite chuyển tiếp API tới `http://127.0.0.1:8000`. Nếu chạy backend từ cùng checkout trên cổng khác, đặt `GEOGUARD_BACKEND_URL` trong `frontend/.env.local`. Khi triển khai bản build tĩnh, chuyển tiếp `/api` và `/evaluate` cùng origin hoặc đặt `VITE_API_URL` tới địa chỉ backend trước khi build.

API cung cấp mẫu qua `GET /api/samples` và tra địa chỉ Việt Nam qua `GET /api/geocode?q=...`.

## Chạy bằng Docker

Từ thư mục gốc, chạy:

```powershell
docker compose up -d --build
docker compose ps
```

Mở [GeoGuard Docker](http://localhost:8080). Nginx phục vụ frontend và chuyển tiếp API đến FastAPI trong mạng nội bộ Compose. Dữ liệu SQLite nằm ở `.docker-data/geoguard.db`; thư mục này được giữ qua lần build và restart.

Nếu muốn chuyển lịch sử từ bản chạy Windows, tạo bản sao SQLite của `backend/geoguard.db` sang `.docker-data/geoguard.db` khi chưa có dữ liệu Docker. Không ghi đè cơ sở dữ liệu Docker đã tồn tại.

## Network Lab (WireGuard)

GeoGuard Network Lab tách Control Plane (FastAPI + SQLite) và Data Plane (WireGuard, agent và Linux gateway). Phiên lab truyền tải thực trong môi trường Docker; trình duyệt và mạng của Windows vẫn dùng kết nối hiện tại. Lab có ba WireGuard gateway thực tế với các điều kiện mạng `tc netem`; Routing Engine xếp hạng gateway và tự động chuyển dự phòng khi bật failover. Các gateway trên VPS được bổ sung sau.

Bật toàn bộ lab từ thư mục gốc:

```powershell
docker compose -f compose.yaml -f compose.network.yaml up -d --build --wait
docker compose -f compose.yaml -f compose.network.yaml ps -a
```

Mở [GeoGuard Docker](http://localhost:8080), chọn **Mạng & VPN**, tạo tài khoản admin đầu tiên từ localhost rồi chọn khu vực Lab Docker. Các phần Overview, Location, VPN, Gateways, Security, Monitoring và Accounts hỗ trợ quản lý kết nối, tra IP/địa chỉ, kiểm tra đường truyền, xem tình trạng từng gateway, dashboard biểu đồ, lịch sử chuyển gateway và phân quyền.

Kết nối một Gateway, vào **Monitoring** rồi chọn **Chạy iPerf3** để đo tốc độ TCP hai chiều qua tunnel. Lịch sử cho phép so sánh từng Gateway và xuất CSV cho báo cáo thực nghiệm.

Quản trị viên có thể demo failover ngay trên giao diện. Trong **VPN**, bật **Tự động khôi phục kết nối** khi có Gateway dự phòng. Tại **Monitoring**, chọn **Mô phỏng sự cố 60 giây** để quan sát quá trình chuyển tuyến và xem lịch sử.

Xem [hướng dẫn Network Lab](docs/network-lab.md) để hiểu sáu module, thực hiện demo có kết nối thật và kiểm thử, xoay khóa, bật recovery hoặc chuẩn bị triển khai VPS.

## Demo và thống kê Tuần 4

- **Demo** có tám kịch bản tương tác: trong vùng, sát biên, ngoài vùng, đổi địa điểm xa, lệch GeoIP, thiếu sai số, TTL và dừng phiên. Các kịch bản dùng API và lưu lịch sử như kiểm thử thủ công. Kịch bản TTL chờ đủ 60 giây theo thời điểm bắt đầu phiên. Ca thiếu quyền và mất mạng được hướng dẫn thao tác riêng.
- **So sánh** hiển thị GPS do trình duyệt cung cấp, tọa độ mô phỏng đang áp dụng và GeoIP mẫu hoặc GeoIP thực đã tra cứu. Khi chưa chạy phiên, điểm mô phỏng được ghi là điểm nháp. Có thể chọn GeoIP và bấm **Xem tất cả vị trí** để xem toàn cảnh; vị trí nhập tay chỉ là vị trí gốc thiết lập.
- **Dashboard** thống kê toàn bộ lịch sử hoặc mười ca gần nhất, gồm phân bố kết quả, số cảnh báo GeoIP và số liệu khoảng cách.
- **Lịch sử** và CSV tiếp tục sử dụng dữ liệu SQLite đã lưu, chỉ xuất các trường tổng hợp đã mô tả trong ca nghiệm thu.

Chạy thử backend tự động trong Docker sau khi build:

```powershell
docker compose run --rm --no-deps backend python -m unittest discover -s tests -v
```

## Tra cứu GeoIP thực tế và kiểm tra kết nối

1. Mở tab **So sánh** rồi bấm **Tra cứu GeoIP thực tế**. Backend gọi dịch vụ [ipwho.is](https://ipwhois.io/documentation) qua HTTPS và lấy IP public của chính kết nối backend/Docker, quốc gia, thành phố, nhà mạng, ASN và tọa độ ước tính nếu có.
2. IP mặc định được che. Bấm **Hiện địa chỉ IP** khi cần xem đầy đủ. Khi tra cứu lần nữa, giao diện cho biết IP public có đổi so với lần trước hay không.
3. Bấm **Dùng GeoIP thực tế để đánh giá** rồi dùng **Xem tất cả vị trí** để so sánh trên bản đồ. Trở lại tab **Kiểm thử**, chọn điểm và chạy đánh giá như bình thường. Cảnh báo chênh GeoIP trên 50 km vẫn được xét độc lập với geofence.
4. Hồ sơ GeoIP thực có hiệu lực 5 phút. Nếu hết hạn hoặc backend khởi động lại, tra cứu lại trước khi dùng. GeoIP mẫu vẫn có thể dùng khi không có mạng.

Vị trí GeoIP chỉ là ước tính của IP public, có thể là địa chỉ đầu ra của NAT, proxy, VPN hoặc mạng backend đặt ở nơi khác. Trong bản Docker chạy trên máy cá nhân, nó giúp kiểm tra kết nối đi ra Internet của máy đó. Tọa độ GPS thật vẫn do trình duyệt cung cấp riêng. Tra cứu chỉ diễn ra sau thao tác bấm của người dùng; không lưu IP public, tọa độ GeoIP thực hoặc thông tin nhà mạng vào SQLite hay CSV. Lịch sử chỉ ghi nhãn nguồn cố định và khoảng cách/cảnh báo tổng hợp.

API `POST /api/geoip/live` tạo hồ sơ tạm. `GET /api/geoip/profiles` tiếp tục trả hồ sơ mẫu. `POST /api/verify` nhận ID hồ sơ tạm hoặc mẫu; ID thực hết hạn hoặc không còn hiệu lực sẽ trả lỗi rõ.

## Lộ trình 4 tuần

| Tuần | Nội dung |
| --- | --- |
| 1 | Dựng backend, frontend, SQLite và dữ liệu mẫu. |
| 2 | Hoàn thiện chọn vị trí, vòng đời phiên mô phỏng và trang điểm danh thử nghiệm. |
| 3 | Haversine, vùng 100 m, TTL 60 giây, GeoIP mẫu, lịch sử SQLite và CSV. |
| 4 | Dashboard thống kê, bản đồ so sánh nguồn vị trí, kịch bản bảo vệ và bộ kiểm thử nghiệm thu. |

Xem [8 ca kiểm thử nghiệm thu](docs/test_cases.md).

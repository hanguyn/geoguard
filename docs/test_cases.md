# Ca kiểm thử nghiệm thu

| Mã | Ca kiểm thử | Thao tác | Kết quả mong đợi |
| --- | --- | --- | --- |
| TC01 | Đổi địa điểm | Chạy mô phỏng ở Hà Nội, sau đó chạy lại tại tâm vùng TP.HCM. | Phiên và kết quả mới dùng tọa độ vừa chọn; mã phiên cũ không còn hiệu lực. |
| TC02 | Trong vùng | Chọn ca 30 m với sai số 10 m. | Hiển thị Trong vùng vì d + a ≤ 100 m. |
| TC03 | Ngoài vùng | Chọn ca 180 m hoặc mô phỏng ở Hà Nội với tâm vùng TP.HCM và sai số 10 m. | Hiển thị Ngoài vùng vì d − a > 100 m. |
| TC04 | Sát ranh giới | Chọn điểm cách đích khoảng 95 m với sai số 10 m. | Hiển thị Cần xác minh vì khoảng sai số giao với ranh giới. |
| TC05 | Thiếu quyền | Mở ứng dụng, từ chối quyền vị trí, rồi thử nhập tọa độ hoặc chọn dữ liệu mẫu. | Hiển thị lỗi quyền truy cập, không chọn mẫu tự động và ghi rõ nguồn điểm gốc sau khi người dùng chọn. |
| TC06 | Lệch GeoIP | Bắt đầu mô phỏng tại tâm vùng ở TP.HCM, chọn GeoIP Mẫu - Hà Nội (ASN VNPT) và nhập a = 10 m. | Hiển thị Trong vùng và cảnh báo GeoIP lệch trên 50 km riêng biệt. |
| TC07 | Dừng phiên | Chọn tâm và điểm mô phỏng. Bắt đầu phiên, mở trang điểm danh và bấm Dừng mô phỏng. Lặp lại với quyền GPS được cấp và bị từ chối. | Tọa độ mô phỏng biến mất ngay. Trang dùng vị trí trình duyệt nếu có hoặc hiển thị Đang chờ vị trí mới... |
| TC08 | Mất mạng | Ngắt kết nối đến API rồi chọn đánh giá. | Hiển thị lỗi kết nối và giữ lịch sử đã tải. |

## Kiểm thử Tuần 3

- Đánh giá điểm mới ghi nhận và để trống ô sai số. Kết quả cần xác minh, với giải thích thiếu a.
- Đánh giá điểm đã ghi nhận trên 60 giây. Kết quả cần xác minh vì dữ liệu hết hạn.
- Kiểm tra biên với d + a = 100 m, d − a = 100 m và d − a > 100 m. Kết quả lần lượt là Trong vùng, Cần xác minh và Ngoài vùng.
- Tải lại trang và mở Bảng kết quả. Các lần đánh giá vẫn có trong SQLite.
- Xuất CSV và kiểm tra tám cột báo cáo, UTF-8 BOM và sự vắng mặt của IP hoặc tọa độ thiết bị. Xác nhận xóa lịch sử và kiểm tra CSV trống chỉ còn tiêu đề.

## Kiểm thử bổ sung Tuần 4

| Mã | Ca kiểm thử | Thao tác | Kết quả mong đợi |
| --- | --- | --- | --- |
| TC09 | Dashboard | Chạy các ca có kết quả trong vùng, ngoài vùng, cần xác minh và có cảnh báo GeoIP. | Tổng lượt, từng nhóm kết quả và số cảnh báo khớp lịch sử. |
| TC10 | So sánh vị trí | Cấp quyền vị trí trình duyệt, bắt đầu mô phỏng và chọn GeoIP mẫu. | Bản đồ phân biệt vị trí thật, phiên mô phỏng và hồ sơ GeoIP; khoảng cách được tính theo đúng các điểm hiển thị. |
| TC11 | Thiếu vị trí hoặc GeoIP | Từ chối GPS hoặc chọn Không dùng GeoIP; kiểm tra khi dừng mô phỏng. | Thành phần so sánh thể hiện nguồn chưa có dữ liệu, không lấy tọa độ mẫu làm vị trí thật hoặc giữ điểm đang hoạt động của phiên đã dừng. |
| TC12 | Kịch bản bảo vệ | Chọn và chạy từng kịch bản demo; đối chiếu kết quả với kết luận mong đợi. | Các kịch bản sử dụng cùng quy tắc và API như chế độ kiểm thử thường, lưu từng kết quả vào lịch sử. |
| TC13 | Giữ dữ liệu Docker | Chạy một ca trong môi trường kiểm thử, khởi động lại backend. | Phiên mô phỏng kết thúc nhưng kết quả SQLite vẫn còn. |
| TC14 | Thiếu sai số | Chọn kịch bản Thiếu sai số rồi chạy. | Kết quả Cần xác minh; lịch sử ghi rõ chưa nhập a. |
| TC15 | TTL hết hạn | Chọn kịch bản Dữ liệu hết hạn, bắt đầu phiên và chờ đếm ngược trên 60 giây. | Nút đánh giá được mở khi hết hạn; kết quả Cần xác minh có giải thích vượt TTL. |

### Kiểm thử backend tự động

Chạy ở thư mục gốc dự án sau khi đã cài các phụ thuộc Python.

```powershell
cd backend
python -m unittest discover -s tests -v
```

Hoặc chạy sau khi build Docker ở thư mục gốc.

```powershell
docker compose run --rm --no-deps backend python -m unittest discover -s tests -v
```

Suite bao phủ các quy tắc Haversine, ba kết quả phân loại, biên sai số, TTL đúng 60 giây và quá 60 giây, vòng đời phiên, hồ sơ GeoIP, lỗi geocoding, khôi phục dữ liệu, CSV UTF-8 BOM và xóa lịch sử. Mỗi kiểm thử API sử dụng SQLite tạm riêng. Ca quyền vị trí trình duyệt, mất kết nối từ frontend, Dashboard và thao tác demo cần được nghiệm thu thêm trên giao diện.

### Kiểm thử trình duyệt tự động

Cần Node.js, Chrome hoặc Chromium và phụ thuộc frontend. Tạo một bản GeoGuard test riêng ở cổng 8081, với volume SQLite riêng, lịch sử rỗng và phiên mô phỏng đã tắt. Từ thư mục gốc dự án:

```powershell
docker compose build
docker compose -f compose.yaml -f compose.test.yaml up -d --no-build --wait
cd frontend
npm ci
$env:GEOGUARD_TEST_URL='http://localhost:8081'
npm run test:e2e
```

Sau khi kiểm thử, trở về thư mục gốc để dừng bản test:

```powershell
cd ..
docker compose -f compose.yaml -f compose.test.yaml down
```

Chỉ thêm `-v` vào lệnh dừng có đủ hai tệp Compose khi cần đặt lại dữ liệu của bản test cô lập.

Nếu cần, đặt biến `GEOGUARD_CHROME_PATH` tới tệp Chrome/Chromium, hoặc `PLAYWRIGHT_MODULE` tới vị trí package `playwright-core`. Suite mặc định chạy đầy đủ kịch bản TTL và chờ trên 60 giây thực. Chỉ đặt `GEOGUARD_SKIP_TTL=1` khi cần kiểm tra nhanh. Suite sử dụng tọa độ GPS tổng hợp do trình duyệt kiểm thử cung cấp.

Suite từ chối URL bản chính hoặc dữ liệu có sẵn. Nó chạy qua UI và API thật của môi trường test, kiểm tra lịch sử và CSV, xác nhận không có bản ghi ngoài những ca đã tạo trước khi thử xóa toàn bộ lịch sử.

## GeoIP thực tế và chẩn đoán mạng

| Mã | Ca kiểm thử | Thao tác | Kết quả mong đợi |
| --- | --- | --- | --- |
| TC16 | Tra cứu chủ động | Mở tab So sánh rồi bấm Tra cứu GeoIP thực tế. | Chỉ sau khi bấm mới gọi dịch vụ; hiển thị thông tin IP được che, ASN/nhà mạng và tọa độ nếu có. |
| TC17 | So sánh IP | Tra cứu lặp trên cùng kết nối hoặc sau khi người dùng tự đổi mạng. | Hiển thị IP chưa thay đổi hoặc IP đã thay đổi theo dữ liệu thực tế nhận được. |
| TC18 | Đánh giá bằng GeoIP thực | Chọn hồ sơ thực, đặt điểm mô phỏng và chạy đánh giá. | Bản đồ và kết quả có nhãn GeoIP thực; cảnh báo chênh lệch lớn giữ độc lập với kết luận vùng. |
| TC19 | Hết hạn và lỗi dịch vụ | Chờ hồ sơ hết hạn hoặc ngắt kết nối đến dịch vụ. | Giao diện yêu cầu tra cứu lại; API từ chối ID thực không còn hiệu lực, hồ sơ mẫu vẫn dùng được. |
| TC20 | Riêng tư | Xem lịch sử và xuất CSV sau đánh giá bằng GeoIP thực. | Không chứa IP công cộng, tọa độ GeoIP thực hoặc dữ liệu nhà mạng. |

Chạy kiểm thử trình duyệt GeoIP trên môi trường Docker test riêng nói trên:

```powershell
cd frontend
$env:GEOGUARD_TEST_URL='http://localhost:8081'
npm run test:geoip
```

Bộ kiểm thử dùng phản hồi GeoIP giả lập để kiểm tra thao tác chủ động, che IP, chọn nguồn, thay đổi IP, lỗi và hết hạn mà không ghi dữ liệu kiểm thử vào lịch sử. Bộ kiểm thử Python kiểm tra việc xác thực hồ sơ GeoIP, cảnh báo độc lập và dữ liệu CSV.

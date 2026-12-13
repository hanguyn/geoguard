# Ca kiểm thử nghiệm thu

| Mã | Ca kiểm thử | Thao tác | Kết quả mong đợi |
| --- | --- | --- | --- |
| TC01 | Đổi địa điểm | Chuyển điểm thiết bị từ Hà Nội sang điểm đích. | Vị trí thiết bị trên bản đồ và kết quả đánh giá mới phản ánh tọa độ đã đổi. |
| TC02 | Trong vùng | Đặt thiết bị tại điểm đích với sai số 10 m. | Hiển thị Trong vùng vì d + a ≤ 100 m. |
| TC03 | Ngoài vùng | Chọn điểm thiết bị Hà Nội và điểm đích TP.HCM với sai số 10 m. | Hiển thị Ngoài vùng vì d − a > 100 m. |
| TC04 | Sát ranh giới | Chọn điểm cách đích khoảng 95 m với sai số 10 m. | Hiển thị Cần xác minh vì khoảng sai số giao với ranh giới. |
| TC05 | Thiếu quyền | Mở ứng dụng, từ chối quyền vị trí, rồi thử nhập tọa độ hoặc chọn dữ liệu mẫu. | Hiển thị lỗi quyền truy cập, không chọn mẫu tự động và ghi rõ nguồn điểm gốc sau khi người dùng chọn. |
| TC06 | Lệch GeoIP | Đối chiếu thiết bị tại TP.HCM với GeoIP mẫu Hà Nội. | Tính được độ lệch lớn và hiển thị tín hiệu đối chiếu theo quy tắc của bản demo. |
| TC07 | Dừng phiên | Chọn tâm và điểm mô phỏng. Bắt đầu phiên, mở trang điểm danh và bấm Dừng mô phỏng. Lặp lại với quyền GPS được cấp và bị từ chối. | Tọa độ mô phỏng biến mất ngay. Trang dùng vị trí trình duyệt nếu có hoặc hiển thị Đang chờ vị trí mới... |
| TC08 | Mất mạng | Ngắt kết nối đến API rồi chọn đánh giá. | Hiển thị lỗi kết nối và giữ lịch sử đã tải. |
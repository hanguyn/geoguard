# Ca kiểm thử nghiệm thu

| Mã | Ca kiểm thử | Thao tác | Kết quả mong đợi |
| --- | --- | --- | --- |
| TC01 | Đổi địa điểm | Chuyển điểm thiết bị từ Hà Nội sang điểm đích. | Vị trí thiết bị trên bản đồ và kết quả đánh giá mới phản ánh tọa độ đã đổi. |
| TC02 | Trong vùng | Đặt thiết bị tại điểm đích với sai số 10 m. | Hiển thị Trong vùng vì d + a ≤ 100 m. |
| TC03 | Ngoài vùng | Chọn điểm thiết bị Hà Nội và điểm đích TP.HCM với sai số 10 m. | Hiển thị Ngoài vùng vì d − a > 100 m. |
| TC04 | Sát ranh giới | Chọn điểm cách đích khoảng 95 m với sai số 10 m. | Hiển thị Cần xác minh vì khoảng sai số giao với ranh giới. |
| TC05 | Thiếu quyền | Từ chối quyền vị trí của trình duyệt rồi chọn lấy vị trí hiện tại. | Hiển thị lỗi quyền truy cập và giữ tọa độ hiện có. |
| TC06 | Lệch GeoIP | Đối chiếu thiết bị tại TP.HCM với GeoIP mẫu Hà Nội. | Tính được độ lệch lớn và hiển thị tín hiệu đối chiếu theo quy tắc của bản demo. |
| TC07 | Dừng phiên | Bắt đầu phiên theo dõi vị trí, sau đó dừng và thay đổi vị trí. | Tọa độ ngừng cập nhật từ phiên đã dừng. |
| TC08 | Mất mạng | Ngắt kết nối đến API rồi chọn đánh giá. | Hiển thị lỗi kết nối và giữ lịch sử đã tải. |
# GeoGuard Network Lab

## Phạm vi và cách vận hành

GeoGuard gồm hai mặt phẳng. Control Plane chạy FastAPI và lưu tài khoản, đăng ký Gateway, phiên quan sát được cùng nhật ký kiểm soát truy cập trong SQLite. Data Plane chạy WireGuard thật trong một agent Linux và ba container gateway riêng. Nginx phục vụ giao diện và chuyển yêu cầu quản lý đến backend.

```mermaid
flowchart LR
  UI[Trình duyệt] --> N[Nginx]
  N --> API[FastAPI Control Plane]
  API --> DB[(SQLite)]
  API -->|HTTP nội bộ có token| A[VPN Agent]
  A <-->|WireGuard UDP 51820| G1[lab-01]
  A -. Gateway dự phòng .-> G2[lab-02]
  A -. Gateway dự phòng .-> G3[lab-03]
  G1 --> NET[Internet]
  G2 --> NET
  G3 --> NET
```

Internet của Windows và trình duyệt vẫn sử dụng mạng hiện tại. Tunnel, định tuyến, DNS và firewall của lab chỉ hoạt động trong namespace mạng của container agent. Hai luồng đi ra Internet có thể cùng Public IP vì gateway và agent đặt trên cùng máy Docker. Khi chưa provision một VPS, vùng Nhật Bản hay Singapore chỉ là mục tiêu hoặc bản ghi quản lý.

### Khởi động trên Docker Desktop

Docker Desktop phải hoạt động ở chế độ Linux containers (WSL2 trên Windows). Kernel của môi trường Docker phải hỗ trợ WireGuard và quyền NET_ADMIN trong container.

Tại thư mục gốc dự án:

```powershell
docker compose -f compose.yaml -f compose.network.yaml up -d --build --wait
docker compose -f compose.yaml -f compose.network.yaml ps -a
```

Dịch vụ `vpn-provision` hoàn thành một lần với mã thoát 0 là trạng thái bình thường. `backend`, `frontend`, `vpn-agent`, `vpn-gateway`, `vpn-gateway-02` và `vpn-gateway-03` phải đang chạy, các dịch vụ có healthcheck phải healthy. Mở [GeoGuard](http://localhost:8080), chọn **Mạng & VPN**. Phần Định vị & Điểm danh hiện có vẫn sử dụng được.

### Thiết lập tài khoản và chạy demo

1. Tạo quản trị viên ở lần mở đầu tiên ngay trên localhost. Chọn tên 3–40 ký tự ASCII (chữ, số, dấu chấm, gạch dưới, gạch ngang; bắt đầu bằng chữ hoặc số) và mật khẩu 15–256 ký tự. Giữ thông tin đăng nhập để sử dụng lại.
2. Chọn **Overview** hoặc **VPN**. Chọn **Lab Docker**, bấm tìm Gateway. Routing Engine xếp hạng ba gateway theo telemetry thực; đặt trọng số hoặc chọn một gateway đủ điều kiện từ bảng xếp hạng.
3. Bấm kết nối và chờ WireGuard agent trả trạng thái `connected`. Quan sát handshake, RX/TX và phiên kết nối.
4. Tại **Security**, kiểm tra cấu hình và tuyến. Khi cần đối chiếu Public IP, chọn nút xác minh thêm Public IP để agent truy vấn dịch vụ ipwho.is từ namespace lab.
5. Tại **Monitoring**, xem biểu đồ latency, packet loss, throughput, CPU/RAM, số kết nối, so sánh từng gateway và lịch sử phiên. Số liệu chưa đo được xuất hiện dưới dạng dấu —.
6. Khi muốn kết thúc, bấm ngắt phiên. Quản trị viên có thể tạo tài khoản mới và xem audit trong **Accounts**.

Agent phải chứng minh một HTTP probe chạy qua tunnel và quan sát được địa chỉ nguồn VPN, cùng với handshake. Việc chỉ tạo interface WireGuard chưa đủ để báo kết nối thành công.

## Sáu module trong bản lab

| Module | Chức năng hiện có | Phạm vi cần mở rộng |
| --- | --- | --- |
| Geolocation Intelligence | Public IP, IP geolocation, ISP/ASN, tìm địa danh toàn cầu, reverse geocoding, bản đồ so sánh vị trí IP đã tra cứu, mục tiêu và IP đầu ra đo từ agent; GeoIP/GPS trong phần Định vị | IP classification phụ thuộc dữ liệu nguồn, tính năng bảo mật IP không có trong gói ipwho.is miễn phí. |
| VPN Infrastructure | WireGuard thật (ba gateway và một agent, một tunnel hoạt động tại một thời điểm), cấp phát IP VPN riêng, quản lý khóa và xoay khóa thủ công, connect/disconnect/reconnect, forwarding/NAT, DNS trong lab | Provision VPS, agent trên thiết bị người dùng và cấp phát nhiều peer. |
| Multi-region Gateway Management | SQLite lưu inventory Gateway, chọn vùng, telemetry từng gateway lab và đăng ký Gateway khác bởi admin | Tự động provision và phân phối cấu hình tới các agent ở nhiều khu vực. Gateway đăng ký ngoài lab mang trạng thái planned đến khi được cấu hình và có telemetry. |
| Intelligent Routing Engine | Xếp hạng nhiều gateway đủ điều kiện theo độ trễ, mất gói, tải, băng thông và trọng số; cùng quy tắc cho failover | Đo băng thông khả dụng và đánh giá các gateway triển khai trên VPS. |
| Network Security & Verification | Kiểm tra route, HTTP tunnel probe, DNS, IPv6, kill switch, Public IP egress khi yêu cầu, xác thực/RBAC và audit | Đo rò rỉ WebRTC/DNS trên trình duyệt hoặc thiết bị thực sự đi qua VPN, xoay khóa định kỳ, xác minh vùng khi có gateway ở xa. |
| Network Monitoring & Automation | Agent đo từng gateway định kỳ, RX/TX, throughput theo số byte, CPU/RAM container, lịch sử telemetry, biểu đồ và failover có giới hạn | Giám sát hạ tầng VPS, lưu chuỗi thời gian dài hạn hơn và cảnh báo vận hành. |

## Multi-Gateway Docker Lab

Các gateway có khóa WireGuard riêng; agent thiết lập một tunnel đến peer đã chọn. Ba hồ sơ mạng có điều kiện `tc netem` tại underlay của gateway để tạo chênh lệch mạng có thể lặp lại.

| Gateway | Dịch vụ Compose | Độ trễ cấu hình | Mất gói cấu hình |
| --- | --- | ---: | ---: |
| `lab-01` | `vpn-gateway` | 20 ms | 0% |
| `lab-02` | `vpn-gateway-02` | 80 ms | 2% |
| `lab-03` | `vpn-gateway-03` | 150 ms | 5% |

Đây là thông số cấu hình lab. Dashboard hiển thị số đo ping và mất gói thực tế từ probe với nhãn riêng, vì kết quả đo thay đổi theo tải và số mẫu. Các gateway sử dụng region `LAB` và cùng đường ra Internet của Docker. Vị trí quốc gia được kiểm chứng sau khi có gateway trên VPS.

## Quy tắc Routing Engine

Điểm lựa chọn nằm trong khoảng 0–1000; điểm nhỏ được ưu tiên. Chi phí độ trễ chuẩn hóa theo 300 ms, packet loss và mức tải theo 100%, thiếu băng thông theo mốc 100 Mbps. Với chỉ số chưa đo được, hệ thống sử dụng chi phí tối đa và giữ trường đo là null. Gateway không khả dụng, planned, số đo lỗi thời hoặc mất gói 100% bị loại khỏi các ứng viên kết nối.

Trọng số mặc định API gồm 35% độ trễ, 30% mất gói, 20% tải và 15% băng thông. Giao diện cho phép chỉnh trọng số, API chuẩn hóa theo tổng trọng số lớn hơn 0. CPU/RAM sử dụng số liệu cgroup của agent (RAM giới hạn 256 MiB trong lab). Mức tải lấy từ CPU cgroup của gateway qua private probe. Băng thông khả dụng chưa có phép đo và được giữ null.

## Đo tốc độ tunnel bằng iPerf3

1. Đăng nhập bằng tài khoản admin hoặc operator. Trong **VPN**, kết nối một Gateway của Lab Docker.
2. Mở **Monitoring → Đo tốc độ tunnel bằng iPerf3** và bấm **Chạy iPerf3**. Agent tạo một luồng TCP tải lên trong 3 giây, sau đó đo chiều tải xuống trong 3 giây. Hãy giữ kết nối cho đến khi kết quả xuất hiện.
3. Để so sánh, chọn Gateway khác trong **VPN**, bấm **Kết nối lại** rồi đo lần nữa. Bảng lịch sử hiển thị 20 lần đo mới nhất. Nút **Xuất CSV iPerf3** tải tối đa 200 bản ghi trong SQLite. Viewer có quyền đọc và xuất lịch sử.

Mỗi lần đo chỉ đi giữa hai địa chỉ tunnel nội bộ qua WireGuard, đến máy chủ iPerf3 trên cổng 5201. Không công bố cổng này ra máy Windows. Agent kiểm tra peer, route, handshake và kill switch trước và sau phép đo. Backend chỉ lưu kết quả đủ hai chiều của cùng phiên, từ chối phép đo trùng lặp đang chạy và ghi nhận thao tác vào audit.

Các giá trị Mbps phản ánh dữ liệu TCP bên nhận trong thời gian đo. Số lần gửi lại lấy từ bên gửi. Phép đo tạo lưu lượng trong lab, vì vậy biểu đồ throughput có thể tăng trong lúc chạy. Kết quả thay đổi theo điều kiện netem và tải máy Docker. Đây là tải thử trên tunnel cục bộ; chỉ số băng thông khả dụng của Routing Engine vẫn để trống. Tham khảo [hướng dẫn iPerf3](https://software.es.net/iperf/invoking.html).

## Bảo mật và Automatic Recovery

- Dịch vụ provision sinh khóa riêng WireGuard tại từng volume của agent và gateway. Khóa và token nội bộ nằm trong các Docker volume riêng, gồm volume khóa cho từng gateway, `vpn-agent-keys` và `vpn-agent-token`, được mount chỉ đọc ở container sử dụng. Chỉ token agent được chia sẻ giữa backend và agent.
- Mỗi gateway cô lập sử dụng cặp IP tunnel `10.66.77.1/24` và `10.66.77.2/32`; agent chỉ có một tunnel hoạt động. Hai mạng underlay và control mặc định lần lượt là `172.29.240.0/24` và `172.29.241.0/24`.
- Khi kết nối, kill switch cài đặt firewall trong client container. Lưu lượng Internet đi qua interface `geoguard0`, các kết nối quản lý cần thiết và probe/UDP handshake đến những địa chỉ nội bộ gateway đã provision được cho phép. Khi tunnel lỗi, firewall vẫn hoạt động; ngắt kết nối có chủ ý mới hoàn nguyên route/DNS và gỡ firewall ở container agent.
- Automatic Failover tắt mặc định. Operator/Admin có thể bật trong phần VPN hoặc qua `POST /api/network/recovery` với `{"enabled":true}`. Khi agent báo lỗi, backend đánh giá gateway dự phòng dựa trên số đo mới và cùng bộ trọng số đã chọn. Nếu hết lựa chọn, session tiếp tục ở trạng thái lỗi với kill switch. Backend quan sát mỗi 5 giây; mỗi sự cố cho phép tối đa 3 lần kết nối thất bại liên tiếp (backoff 5/10/20 giây). Khi hết ứng viên, hệ thống ghi nhận một sự kiện và tiếp tục quan sát. Mỗi lần thử được ghi vào SQLite cùng thời điểm, kết quả, lý do và thời lượng từ khi bắt đầu thao tác đến khi nhận trạng thái xác nhận. Chính sách bật/tắt và trọng số của phiên được lưu trong SQLite. Disconnect sẽ tắt failover; agent được phát hiện ở một phiên khác sẽ không tự áp dụng opt-in trước đó.
- Mật khẩu được PBKDF2-HMAC-SHA256 với salt riêng và 600.000 vòng. Bearer token ngẫu nhiên được lưu hash, hết hạn sau 8 giờ, có thu hồi khi logout và thay đổi tài khoản. Giao diện giữ token trong bộ nhớ của phiên.
- RBAC gồm admin (quản lý gateway, tài khoản, audit, kết nối), operator (kết nối, ngắt, kiểm chứng và recovery), viewer (chỉ xem trạng thái, inventory, đề xuất tuyến và lịch sử).
- Bootstrap quản trị viên chỉ chấp nhận host localhost/loopback. Giao diện hiện bind `127.0.0.1:8080`; để triển khai máy chủ cần HTTPS, định danh và phân quyền phù hợp.
- Kiểm tra Location Verification đối chiếu mã quốc gia đích của gateway với quốc gia Public IP quan sát khi có dữ liệu; các gateway lab không có quốc gia đích nên kết quả là unknown.
- Security kiểm tra DNS resolver và tên probe trong namespace agent; WebRTC của trình duyệt chưa được đo qua tunnel lab. IPv6 pass có nghĩa IPv6 của client container bị tắt và không có default route. Public IP là kết quả quan sát bởi dịch vụ bên ngoài tại thời điểm được yêu cầu.

- Backend lưu lịch sử telemetry của agent và từng gateway trong SQLite theo giới hạn lưu trữ. Dữ liệu được giữ khi backend restart; trường đo hết hạn được bỏ trống. Timeline failover lưu cả kết quả thành công và lỗi để đối chiếu khi demo.

### Xoay khóa WireGuard của lab

Quản trị viên máy Docker có thể lên lịch khoảng gián đoạn kết nối để sinh lại cặp khóa. Thao tác áp dụng cho agent và cả ba gateway trong cùng lab.

1. Ngắt kết nối từ giao diện.
2. Tại thư mục gốc, dừng agent và ba gateway rồi thực hiện provision khóa mới.

```powershell
docker compose -f compose.yaml -f compose.network.yaml stop vpn-agent vpn-gateway vpn-gateway-02 vpn-gateway-03
docker compose -f compose.yaml -f compose.network.yaml run --rm -e GEOGUARD_ROTATE_KEYS=1 vpn-provision
docker compose -f compose.yaml -f compose.network.yaml up -d --wait vpn-gateway vpn-gateway-02 vpn-gateway-03 vpn-agent
```

3. Kết nối lại và chạy kiểm chứng tuyến/handshake để xác nhận peer mới. Các khóa private vẫn nằm trong volume riêng. Xoay khóa cần cập nhật tất cả peer cùng lúc; tránh đưa file khóa vào mã nguồn, bản sao SQLite hoặc ảnh chụp màn hình.

### Kịch bản demo Automatic Failover trên giao diện

1. Đăng nhập bằng tài khoản admin. Trong **VPN**, kết nối một Gateway của Lab Docker và bật **Tự động khôi phục kết nối**. Cần ít nhất một Gateway dự phòng khỏe trong cùng vùng.
2. Mở **Monitoring**. Ở thẻ **Thử chuyển Gateway khi mất kết nối**, bấm **Mô phỏng sự cố 60 giây**. Agent chặn đường đến Gateway đang dùng bằng một tuyến IPv4 riêng trong container của nó. Gateway và mạng máy Windows vẫn hoạt động.
3. Chờ phép đo tunnel phát hiện sự cố. Routing Engine dùng trọng số của phiên để chọn peer dự phòng. Theo dõi trạng thái Gateway đích và **Lịch sử chuyển Gateway**. Thời lượng ghi trong bảng tính từ lúc bắt đầu kết nối lại đến khi agent xác nhận thành công.
4. Nhấn **Khôi phục Gateway** để gỡ chặn sớm hoặc để bộ đếm hết 60 giây. Ngắt phiên cũng gỡ chặn. Sau khi phục hồi, Gateway ban đầu có thể được chọn lại khi đủ điều kiện. Phiên đang kết nối qua Gateway dự phòng tiếp tục ở đó.
5. Kiểm chứng trạng thái trong **Security**. Dừng mô phỏng trước khi chạy iPerf3.

### Kịch bản dừng container Gateway bằng Docker Compose

1. Chọn **Lab Docker** ở VPN, dùng trọng số chỉ ưu tiên độ trễ nếu muốn demo thứ tự ổn định và kết nối `lab-01`.
2. Bật **Tự động khôi phục kết nối**. Mở Monitoring để theo dõi số đo và lịch sử chuyển gateway.
3. Dừng gateway đang hoạt động trong lab bằng lệnh PowerShell sau. Đây là một thao tác gây gián đoạn có chủ ý trong Docker Lab.

```powershell
docker compose -f compose.yaml -f compose.network.yaml stop vpn-gateway
```

4. Quan sát gateway chuyển sang lỗi, agent bảo vệ lưu lượng và backend nối đến một gateway dự phòng đủ điều kiện. Chạy kiểm chứng Security lần nữa sau khi chuyển. Dashboard ghi nhận thời lượng thực của lần khôi phục.
5. Khởi động gateway ban đầu lại rồi ngắt phiên trong giao diện khi demo xong.

```powershell
docker compose -f compose.yaml -f compose.network.yaml start vpn-gateway
```

## API Control Plane

Các API mạng sử dụng prefix `/api/network`. Sau khi login, gửi `Authorization: Bearer <token>`. Các endpoint quản lý dưới đây có phân quyền phía backend.

| API | Quyền | Mục đích |
| --- | --- | --- |
| `GET /auth/status` | Public | Trạng thái cấu hình tài khoản |
| `POST /auth/bootstrap` | Localhost, chưa có admin | Tạo admin đầu tiên |
| `POST /auth/login`, `POST /auth/logout` | Tài khoản/phiên | Xác thực và thu hồi token |
| `GET/POST /auth/users`, `PATCH /auth/users/{id}`, `GET /auth/audit` | Admin | Quản lý tài khoản và audit |
| `POST /location/ip` | Đã đăng nhập | Tra IP public nhập vào hoặc IP đầu ra backend |
| `GET /location/search?q=...`, `GET /location/reverse?lat=...&lon=...` | Đã đăng nhập | Tìm địa danh/đổi tọa độ thành địa danh |
| `GET /gateways`, `GET /status`, `GET /metrics`, `GET /sessions` | Đã đăng nhập | Inventory, telemetry và phiên |
| `GET /monitoring/history?limit=100` | Đã đăng nhập | Lịch sử telemetry theo phiên trong SQLite |
| `GET /monitoring/gateways/history?limit=100` | Đã đăng nhập | Lịch sử đo từng gateway |
| `GET /failover/events` | Đã đăng nhập | Lịch sử chuyển gateway, thời lượng và kết quả |
| `GET /lab/outage` | Đã đăng nhập | Trạng thái chặn Gateway trong lab và hạn tự gỡ |
| `POST /lab/outage` | Admin | Chặn Gateway đang dùng trong 60 giây, nhận `{"gateway_id":"lab-01"}` |
| `POST /lab/restore` | Admin | Gỡ chặn sớm với body `{}` |
| `POST /benchmark` | Operator/Admin | Đo TCP hai chiều của Gateway đang kết nối, tùy chọn gửi `{"gateway_id":"lab-01"}` |
| `GET /benchmarks?limit=20` | Đã đăng nhập | Lịch sử phép đo mới nhất, tối đa 200 dòng |
| `GET /benchmarks/export-csv` | Đã đăng nhập | CSV UTF-8 BOM gồm mã phép đo, Gateway, thời điểm UTC, tốc độ, thời lượng, số lần gửi lại |
| `POST /gateways` | Admin | Đăng ký Gateway |
| `GET /routing/recommend?region=LAB`, `POST /routing/recommend` | Đã đăng nhập | Đề xuất Gateway theo trọng số |
| `POST /connect`, `POST /reconnect`, `POST /disconnect` | Operator/Admin | Điều khiển kết nối |
| `GET /security/verify?public_ip=false` | Operator/Admin | Xác minh bảo mật; tham số true mới thực hiện truy vấn Public IP bên ngoài |
| `GET /recovery`, `POST /recovery` | Đọc/Operator hoặc Admin | Trạng thái và thiết lập recovery |

## Kiểm thử

Kiểm thử logic agent/gateway bằng Python trên máy phát triển (dữ liệu cgroup và network được giả lập). Sau khi build image, chạy unit tests của backend:

```powershell
python -m unittest discover -s tests -p 'test_agent_metrics.py' -v
docker compose run --rm --no-deps backend python -m unittest discover -s tests -v
```

Để chạy smoke test tích hợp, tạo project riêng trên cổng 8081. Nếu lab chính đang chạy, chọn subnet test khác để tránh xung đột. Các volume test tách biệt với SQLite và khóa của bản chính.

```powershell
$env:GEOGUARD_LAB_UNDERLAY_PREFIX='172.29.242'
$env:GEOGUARD_LAB_CONTROL_PREFIX='172.29.243'
docker compose -p geoguard-network-acceptance -f compose.yaml -f compose.test.yaml -f compose.network.yaml up -d --build --wait
$env:GEOGUARD_NETWORK_SMOKE_URL='http://localhost:8081'
$env:GEOGUARD_NETWORK_SMOKE_ISOLATED='1'
$env:GEOGUARD_NETWORK_SMOKE_USERNAME='network-smoke-admin'
$env:GEOGUARD_NETWORK_SMOKE_PASSWORD=(python -c "import secrets; print(secrets.token_urlsafe(24))")
python tests/network_smoke.py
```

Smoke test yêu cầu cơ sở dữ liệu mới chưa bootstrap và thực hiện các bước tạo admin, đăng ký một Gateway planned, RBAC, đề xuất theo vùng, kết nối WireGuard, kiểm chứng tunnel, lịch sử telemetry, recovery, ngắt kết nối, kiểm tra phiên và audit. Nó tự từ chối các cổng ứng dụng chính. Để thử failover đầy đủ qua nhiều gateway, dùng bộ kiểm thử chuyên biệt bên dưới. Truy vấn Public IP ngoài mạng là tùy chọn qua `GEOGUARD_NETWORK_SMOKE_PUBLIC_IP=1`.

Để kiểm thử tự động cả ba tunnel thật, 2 lần chuyển dự phòng, mất toàn bộ gateway, khôi phục khi gateway quay lại và lưu lịch sử qua restart backend, dùng project **`geoguard-multi-qa`** mới trên cổng 8081. Nếu đang chạy project smoke ở cổng này, hãy dừng project đó trước.

```powershell
$env:GEOGUARD_LAB_UNDERLAY_PREFIX='172.29.242'
$env:GEOGUARD_LAB_CONTROL_PREFIX='172.29.243'
docker compose -p geoguard-multi-qa -f compose.yaml -f compose.test.yaml -f compose.network.yaml up -d --build --wait
$env:GEOGUARD_MULTIGATEWAY_TEST='1'
python tests/multi_gateway_acceptance.py
docker compose -p geoguard-multi-qa -f compose.yaml -f compose.test.yaml -f compose.network.yaml down -v
```

Bộ kiểm thử cảnh báo khi xác thực project/cổng không đúng và từ chối cơ sở dữ liệu đã bootstrap. Các lệnh dừng/bật gateway và restart backend chỉ áp dụng cho project test đã xác nhận trên.

Bộ kiểm thử trên trình duyệt cũng dùng một cơ sở dữ liệu test chưa bootstrap. Với project mới hoặc volume test đã được tạo lại, chạy từ thư mục `frontend` với Chrome/Chromium cài sẵn:

```powershell
$env:GEOGUARD_TEST_URL="http://localhost:8081"
npm run test:network
```

Sau khi test, dọn đúng project riêng; tùy chọn `-v` chỉ dùng khi bạn muốn xóa volume kiểm thử để chạy lại từ trạng thái trống.

```powershell
docker compose -p geoguard-network-acceptance -f compose.yaml -f compose.test.yaml -f compose.network.yaml down -v
Remove-Item Env:GEOGUARD_LAB_UNDERLAY_PREFIX,Env:GEOGUARD_LAB_CONTROL_PREFIX,Env:GEOGUARD_NETWORK_SMOKE_URL,Env:GEOGUARD_NETWORK_SMOKE_ISOLATED,Env:GEOGUARD_NETWORK_SMOKE_USERNAME,Env:GEOGUARD_NETWORK_SMOKE_PASSWORD,Env:GEOGUARD_NETWORK_SMOKE_PUBLIC_IP,Env:GEOGUARD_NETWORK_SMOKE_OUTAGE -ErrorAction SilentlyContinue
```

## Dừng lab chính

```powershell
docker compose -f compose.yaml -f compose.network.yaml down
```

Lệnh này giữ các volume khóa. Triển khai lại bằng lệnh up sẽ tiếp tục sử dụng khóa đã provision. Để chạy lại ứng dụng Định vị & Điểm danh với Docker cơ bản, dùng `docker compose up -d`.

## Hướng mở rộng đến VPS

1. Chuẩn bị VPS Linux ở khu vực mong muốn, quyền quản trị hợp lệ và địa chỉ UDP có thể truy cập. Trước khi cấu hình, xác nhận subnet, firewall và chính sách truy cập Internet của VPS.
2. Thiết lập WireGuard peer, cấp phát IP riêng duy nhất và IP forwarding/NAT tại VPS. Tạo khóa private tại từng endpoint, phân phối public key qua kênh quản trị tin cậy.
3. Cấu hình agent để hỗ trợ peer VPS, DNS và kill switch trên namespace/thiết bị mục tiêu, cấp quyền hệ điều hành có kiểm soát. Agent lab hiện provision ba peer cố định trong Docker.
4. Đăng ký Gateway trong Control Plane, tích hợp health telemetry từ gateway/agent thật, và xác minh IP đầu ra trước khi báo kết nối thành công.
5. Triển khai HTTPS, quản trị token và khóa an toàn; đo DNS, IPv6/WebRTC từ chính môi trường client đi qua tunnel. Mở rộng failover đã kiểm chứng trong lab đến các VPS thực tế.

Tài liệu tham chiếu: [WireGuard Quick Start](https://www.wireguard.com/quickstart/), [wg-quick](https://man7.org/linux/man-pages/man8/wg-quick.8.html), [OWASP Password Storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html), [Nominatim Usage Policy](https://operations.osmfoundation.org/policies/nominatim/).

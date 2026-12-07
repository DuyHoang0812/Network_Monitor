# Network Monitor

## Giới thiệu dự án

Network Monitor là ứng dụng giám sát tài nguyên của nhiều máy Linux theo mô hình **Admin/Agent**. Người quản trị theo dõi các máy từ một giao diện terminal tập trung, xem mức sử dụng tài nguyên, lưu lượng mạng và danh sách tiến trình theo thời gian thực.

- **Agent** chạy trên từng máy cần giám sát, thu thập thông tin hệ thống và gửi dữ liệu về Admin.
- **Admin** tiếp nhận kết nối từ nhiều Agent, quản lý trạng thái và lịch sử dữ liệu trong bộ nhớ.
- **TUI (Terminal User Interface)** cung cấp màn hình tổng quan, dashboard chi tiết và bảng tiến trình, thao tác bằng bàn phím.

```text
Máy Agent 01 ──┐
Máy Agent 02 ──┼── TCP/JSON ──▶ Máy Admin ──▶ TUI / Status CLI
Máy Agent ... ─┘

Agent: SystemMetricsCollector → TCPClient
Admin: TCPServer → MultiAgentManager → DataProvider → TUI / Status CLI
```

Các nhóm dữ liệu được thu thập gồm thông tin hệ điều hành và uptime, CPU tổng và từng lõi, RAM/Swap, phân vùng và I/O ổ đĩa, các interface mạng, tốc độ gửi/nhận và thông tin tiến trình.

## Tech stack

| Thành phần | Công nghệ | Vai trò |
|---|---|---|
| Ngôn ngữ | Python ≥ 3.12 | Runtime của Admin và Agent; phiên bản dùng trong hướng dẫn là 3.12 |
| Thu thập tài nguyên | psutil ≥ 7.2.2 | Đọc thông tin CPU, bộ nhớ, ổ đĩa, mạng và tiến trình |
| Giao diện terminal | Textual ≥ 8.2.8, Rich | Xây dựng dashboard, bảng, biểu đồ và hiển thị trong terminal; Rich là dependency của Textual |
| Kết nối | TCP socket, `threading` | Truyền dữ liệu và xử lý các kết nối ở luồng nền |
| Dữ liệu và cấu hình | JSON, dataclass, TOML, `tomllib` | Mô hình dữ liệu, tuần tự hóa message và đọc cấu hình |
| Quản lý môi trường | uv, `uv.lock` | Cài Python, tạo môi trường ảo và đồng bộ dependency |
| Đóng gói | `uv_build`, Wheel, sdist | Build và phân phối package Python |
| Vận hành Linux | systemd, journalctl | Chạy Agent dưới dạng service và theo dõi log |
| Kiểm tra chất lượng | pytest, pytest-cov, Textual Pilot, Ruff | Kiểm thử, đo coverage, kiểm thử TUI, lint và format |

Dependency trực tiếp được khai báo trong [pyproject.toml](pyproject.toml); phiên bản được khóa trong [uv.lock](uv.lock).

## Công nghệ và cơ chế hoạt động

### Thu thập và truyền dữ liệu

Agent thu thập một bản dữ liệu hệ thống (snapshot) theo chu kỳ cấu hình, mặc định **1 giây**. Các tốc độ I/O được tính từ chênh lệch bộ đếm giữa các lần lấy mẫu. Trường không thu thập được sẽ mang giá trị không khả dụng và lỗi được ghi nhận trong `collection_errors`.

Trong chế độ kết nối, Agent chủ động mở kết nối TCP tới Admin, đăng ký bằng ID rồi gửi snapshot. Giao thức sử dụng JSON UTF-8 với tiền tố độ dài 4 byte. Heartbeat giúp phát hiện mất kết nối; Agent tự kết nối lại khi Admin hoạt động trở lại. Mỗi phiên kết nối có ID riêng để dữ liệu của phiên cũ không ảnh hưởng phiên mới.

### Quản lý nhiều máy và lịch sử

Admin nạp danh sách máy từ `hosts.toml` khi khởi động và chỉ chấp nhận những ID được bật. Mỗi Agent có snapshot mới nhất và bộ đệm lịch sử riêng, mặc định **120 mẫu/Agent**. Snapshot cuối cùng và lịch sử vẫn được giữ khi Agent mất kết nối để người dùng xem lại dữ liệu gần nhất.

Dữ liệu giám sát nằm trong bộ nhớ của Admin và mất khi Admin khởi động lại. Ứng dụng chưa có cơ sở dữ liệu hoặc chức năng lưu lịch sử dài hạn.

### Hiển thị và ghi log

TUI đọc dữ liệu qua `DataProvider`, cập nhật giao diện độc lập với chu kỳ thu thập. Log được ghi theo cấu hình, tự xoay khi đạt **5 MiB** và giữ **3 bản sao lưu**. Trong chế độ TUI hoặc status, log console được tắt để tránh xen vào nội dung hiển thị.

Kết nối hiện chưa có TLS hoặc xác thực mật mã; danh sách ID chỉ giới hạn Agent được chấp nhận. Hệ thống phù hợp với mạng nội bộ tin cậy.

## Cài đặt môi trường sử dụng

### Yêu cầu

- Máy Admin và máy Agent sử dụng Linux; Agent chạy nền bằng service cần systemd.
- Python 3.12 và uv. Có thể dùng uv cài Python cho môi trường chạy từ mã nguồn.
- Terminal tương tác để sử dụng TUI. Kích thước từ **120 × 40** giúp xem dashboard thuận tiện; cửa sổ nhỏ hơn sẽ dùng bố cục cuộn.
- Agent truy cập được địa chỉ IPv4 và cổng TCP của Admin, mặc định **9000**. Nếu có firewall, cần cho phép kết nối này.

### Cài uv và dependency

Nếu máy chưa có uv, cài bằng trình cài đặt Linux:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Mở terminal mới để nhận cập nhật `PATH`. Trong thư mục gốc của mã nguồn, chạy:

```bash
uv python install 3.12
uv sync --locked
uv run python -m network_monitor.admin --help
uv run python -m network_monitor.agent --help
```

`uv sync --locked` tạo môi trường `.venv` và cài dependency theo `uv.lock`, bao gồm công cụ phát triển. Khi triển khai bằng Wheel, chỉ cần các dependency runtime như hướng dẫn bên dưới.

### Cấu hình Admin

Chỉnh [config/admin.toml](config/admin.toml). Các thông số chính trong cấu hình mẫu:

| Cấu hình | Giá trị | Ý nghĩa |
|---|---|---|
| `[server].host` | `0.0.0.0` | Lắng nghe trên tất cả interface IPv4 |
| `[server].port` | `9000` | Cổng TCP nhận kết nối Agent |
| `[server].max_connections` | `32` | Giới hạn kết nối đồng thời |
| `[server].backlog` | `32` | Kích thước hàng đợi kết nối chờ |
| `[monitor].heartbeat_timeout` | `10.0` | Thời gian chờ heartbeat, tính bằng giây |
| `[monitor].registration_timeout` | `5.0` | Thời gian chờ Agent đăng ký, tính bằng giây |
| `[monitor].io_timeout` | `1.0` | Timeout đọc message, tính bằng giây |
| `[monitor].max_message_size` | `16777216` | Kích thước payload tối đa, tương đương 16 MiB |
| `[monitor].history_size` | `120` | Số mẫu lịch sử tối đa cho mỗi Agent |
| `[monitor].metrics_stale_after` | `5.0` | Ngưỡng đánh dấu dữ liệu cũ, tính bằng giây |
| `[logging].level` | `DEBUG` | Mức ghi log |
| `[logging].file` | `logs/admin.log` | File log của Admin |

Chu kỳ làm mới TUI/status được điều khiển bằng `--refresh-interval`, mặc định **1 giây**. Trường `[tui].refresh_interval` trong file mẫu hiện chưa được sử dụng.

### Khai báo các máy cần giám sát

Chỉnh [config/hosts.toml](config/hosts.toml), thêm một khối `[[hosts]]` cho mỗi máy:

```toml
[[hosts]]
id = "server-01"
name = "Ubuntu Server 01"
enabled = true

[[hosts]]
id = "server-02"
name = "Ubuntu Server 02"
enabled = true
```

Mỗi `id` phải duy nhất và khớp với `[agent].id` trên máy tương ứng. `name` là tên hiển thị tại Admin; `enabled = false` loại máy khỏi danh sách giám sát và danh sách ID được chấp nhận. Khởi động lại Admin sau khi sửa danh sách host.

### Cấu hình từng Agent

Chỉnh [config/agent.toml](config/agent.toml) trên từng máy. Ví dụ Admin có IPv4 `192.168.1.10`:

```toml
[agent]
id = "server-01"
name = "Ubuntu Server 01"

[server]
host = "192.168.1.10"
port = 9000

[collector]
interval = 1.0

[connection]
heartbeat_interval = 3.0
heartbeat_timeout = 10.0
reconnect_interval = 5.0
connect_timeout = 5.0

[logging]
level = "INFO"
file = "logs/agent.log"
```

Thay địa chỉ ví dụ bằng IPv4 thực tế của Admin mà Agent truy cập được; không dùng `0.0.0.0` làm địa chỉ đích. Trên máy thứ hai, đổi ID thành `server-02` và tên tương ứng. Các giá trị thời gian tính bằng giây và phải lớn hơn 0; `heartbeat_timeout` phải lớn hơn `heartbeat_interval`.

Nếu dùng máy ảo với NAT/DHCP, giữ cấu hình mạng đang hoạt động và kiểm tra đường kết nối từ VM tới Admin.

Các lệnh chạy từ mã nguồn bên dưới giả định terminal đang ở thư mục gốc dự án. Đường dẫn cấu hình và file log tương đối được tính theo **thư mục làm việc hiện tại**. Khi chạy ở nơi khác, dùng đường dẫn tuyệt đối cho `--config`, `--hosts` và `[logging].file`.

## Cách chạy dự án

### Chạy Admin với giao diện TUI

Trên máy quản trị:

```bash
uv run python -m network_monitor.admin \
    --config config/admin.toml \
    --hosts config/hosts.toml \
    --tui
```

Admin hiển thị các máy đã bật trong `hosts.toml` ngay cả khi Agent chưa kết nối. Để thay chu kỳ làm mới, thêm `--refresh-interval 2` vào lệnh trên.

### Chạy Agent gửi dữ liệu về Admin

Trên từng máy cần giám sát, sau khi cài môi trường và sửa cấu hình:

```bash
uv run python -m network_monitor.agent --config config/agent.toml --connect
```

Khi kết nối và đăng ký thành công, máy tương ứng sẽ chuyển sang `ONLINE`; dữ liệu được cập nhật sau khi Admin nhận snapshot. Dùng `Ctrl+C` để dừng tiến trình đang chạy trực tiếp.

Có thể thử nhiều Agent trên cùng máy bằng các file `config/agent-01.toml`, `config/agent-02.toml`, mỗi file dùng một ID riêng có trong `hosts.toml` và đặt địa chỉ Admin là `127.0.0.1`. Chạy mỗi Agent trong một terminal riêng.

### Các chế độ CLI khác

| Chế độ | Lệnh |
|---|---|
| Admin in bảng trạng thái định kỳ | `uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml --status` |
| Admin chỉ chạy TCP server | `uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml` |
| Agent thu thập cục bộ liên tục | `uv run python -m network_monitor.agent --config config/agent.toml` |
| Agent lấy một snapshot dạng tóm tắt | `uv run python -m network_monitor.agent --config config/agent.toml --once` |
| Agent xuất JSON Lines liên tục | `uv run python -m network_monitor.agent --config config/agent.toml --json` |
| Agent xuất một snapshot JSON | `uv run python -m network_monitor.agent --config config/agent.toml --once --json` |

Mỗi lệnh Admin khởi chạy một TCP server; chọn một chế độ tại một thời điểm nếu dùng cùng địa chỉ/cổng. `--tui` và `--status` không dùng chung. Agent `--connect` không dùng chung với `--once` hoặc `--json`. Chế độ thu thập cục bộ không gửi dữ liệu tới Admin.

## Hướng dẫn sử dụng các chức năng

### Màn hình tổng quan — Server Overview

Mỗi máy được hiển thị thành một mục trong danh sách, theo thứ tự cấu hình. Nội dung gồm tên, ID, hostname, trạng thái kết nối, CPU, RAM, dung lượng đã dùng của phân vùng root `/`, tốc độ mạng RX/TX, uptime và số tiến trình. Nếu không có dữ liệu phân vùng `/`, giá trị disk hiển thị `N/A`.

| Phím | Thao tác |
|---|---|
| `↑` / `↓` | Chọn máy; dấu `>` đánh dấu mục đang chọn |
| `Enter` | Mở chi tiết máy đã chọn, kể cả máy đang offline |
| `q` | Thoát Admin từ màn hình tổng quan |
| `Ctrl+C` | Thoát Admin và đóng kết nối an toàn |

### Dashboard chi tiết — Server Detail

Chọn một máy rồi nhấn `Enter`. Phần đầu hiển thị thông tin nhận diện, hệ điều hành, kernel, uptime, trạng thái và tuổi của dữ liệu. Các vùng tài nguyên gồm:

| Vùng | Nội dung |
|---|---|
| CPU | Mức sử dụng tổng, từng lõi, số lõi vật lý/logic, tần số hiện tại, load average 1/5/15 phút và biểu đồ lịch sử |
| Memory | Tổng RAM, Used, Available, Cached, Free, Swap và lịch sử sử dụng RAM |
| Disks | Dung lượng, mức sử dụng từng phân vùng, tốc độ đọc/ghi tổng và từng thiết bị, biểu đồ I/O tổng |
| Network | Tốc độ upload/download, tổng byte truyền/nhận; khi chọn interface có thêm IPv4, trạng thái và tốc độ liên kết |

| Phím | Thao tác |
|---|---|
| `←` / `→` | Chuyển giữa `All` và các interface mạng |
| `Tab` | Chuyển focus giữa các vùng nội dung |
| `↑` / `↓` | Cuộn vùng đang focus |
| `p` | Chuyển qua lại giữa dashboard tài nguyên và danh sách tiến trình |
| `q` | Quay lại Overview, giữ máy đang chọn và vị trí cuộn |
| `Ctrl+C` | Thoát Admin |

Lựa chọn interface thay đổi các số liệu mạng hiện tại; biểu đồ mạng luôn thể hiện **aggregate** do Collector tổng hợp, loại trừ loopback. Tốc độ được lưu theo **byte/giây**, hiển thị bằng đơn vị IEC như KiB/s, MiB/s; vùng Network có thêm giá trị quy đổi bit/giây.

Biểu đồ dùng các mẫu thực nhận, không tạo thêm mẫu khi giao diện làm mới. Các phiên kết nối được ngăn bằng khoảng trống. Khi terminal nhỏ, dashboard chuyển sang bố cục cuộn dọc; các vùng CPU và phân vùng ổ đĩa cũng có thể cuộn riêng.

### Danh sách tiến trình — Process View

Trong Server Detail, nhấn `p` để mở bảng tiến trình. Các cột gồm `PID`, `NAME`, `USER`, `CPU%`, `MEM%`, `RSS` và `STATUS`.

| Phím | Thao tác |
|---|---|
| `c` | Sắp xếp CPU giảm dần, cũng là thứ tự mặc định |
| `m` | Sắp xếp bộ nhớ giảm dần |
| `↑` / `↓` | Chọn tiến trình |
| `Page Up` / `Page Down` | Cuộn bảng theo trang |
| `←` / `→` | Cuộn ngang bảng |
| `p` | Quay về dashboard tài nguyên |
| `q` | Quay về Overview |

Bảng chỉ phục vụ giám sát. Một số thông tin tiến trình có thể không khả dụng do quyền của tài khoản chạy Agent.

### Đọc trạng thái kết nối và dữ liệu

| Trạng thái | Ý nghĩa |
|---|---|
| `ONLINE` | Agent đã đăng ký và kết nối đang hoạt động |
| `OFFLINE` | Agent chưa kết nối hoặc đã mất kết nối |
| `NOT AVAILABLE` | Admin chưa nhận được snapshot của Agent |
| `FRESH` | Dữ liệu thuộc phiên hiện tại, Agent online và chưa vượt ngưỡng cũ |
| `STALE` | Đã có snapshot nhưng dữ liệu quá ngưỡng, Agent offline hoặc snapshot thuộc phiên trước |
| `N/A` | Một chỉ số không có dữ liệu; khác với giá trị thực bằng 0 |

Trạng thái kết nối và độ mới dữ liệu được xét riêng. Heartbeat không làm mới metrics. Sau reconnect, dữ liệu chỉ chuyển về `FRESH` khi nhận snapshot mới. Khi Agent offline, snapshot và bảng tiến trình cuối vẫn hiển thị kèm trạng thái `STALE`.

### Theo dõi log và xử lý sự cố

Khi chạy từ mã nguồn, có thể mở terminal khác để xem log:

```bash
tail -f logs/admin.log
tail -f logs/agent.log
```

| Hiện tượng | Kiểm tra và xử lý |
|---|---|
| Agent không kết nối được | Kiểm tra IPv4 Admin, cổng hai bên, firewall và đường mạng. Dùng `ss -ltn` trên Admin; từ Agent thử `nc -vz ADMIN_IPV4 9000` nếu đã cài netcat |
| ID bị từ chối | Kiểm tra ID trong `hosts.toml` có `enabled = true` và khớp `[agent].id`; dừng Agent khác đang dùng cùng ID |
| Máy ở trạng thái `OFFLINE` | Kiểm tra tiến trình/service, log và kết nối mạng. Agent tự thử kết nối lại khi Admin chưa sẵn sàng |
| Dữ liệu `STALE` dù còn kết nối | Xem lỗi Collector và chu kỳ thu thập; kiểm tra `metrics_stale_after`. Heartbeat và snapshot có chu kỳ riêng |
| Không tìm thấy cấu hình | Dùng đường dẫn tuyệt đối cho `--config` và `--hosts`; lỗi cấu hình lúc khởi động trả mã thoát `2` |
| Không ghi được log | Kiểm tra quyền thư mục và `[logging].file`; đường dẫn tương đối phụ thuộc thư mục chạy lệnh |
| Không khởi động được TUI sau cài Wheel | Kiểm tra đúng môi trường Python và cài lại Wheel có tài nguyên `network_monitor/tui/styles.tcss` |

## Hướng dẫn đóng gói và deployment

### Build package và tạo bộ cài

Từ thư mục gốc mã nguồn:

```bash
uv sync --locked
uv build
```

Với phiên bản hiện tại, kết quả trong `dist/` gồm:

```text
dist/
├── networkmonitor-0.1.0-py3-none-any.whl
└── networkmonitor-0.1.0.tar.gz
```

Wheel dùng để cài đặt ứng dụng; sdist dùng để phân phối mã nguồn package. Cả hai có các module runtime và stylesheet TUI. **Cấu hình mẫu, systemd unit và script kiểm tra không nằm trong các gói này**, cần phân phối riêng.

Tạo bộ cài gồm Wheel, danh sách dependency runtime theo lockfile, cấu hình và service unit:

```bash
mkdir -p dist/network-monitor-deploy/config
mkdir -p dist/network-monitor-deploy/deploy/systemd

uv export --locked --no-dev --no-emit-project \
    --format requirements-txt \
    --output-file dist/network-monitor-deploy/runtime-requirements.txt

cp dist/networkmonitor-0.1.0-py3-none-any.whl dist/network-monitor-deploy/
cp config/admin.toml config/agent.toml config/hosts.toml dist/network-monitor-deploy/config/
cp deploy/systemd/network-monitor-agent.service dist/network-monitor-deploy/deploy/systemd/

tar -czf dist/network-monitor-deploy.tar.gz -C dist network-monitor-deploy
```

Chuyển `dist/network-monitor-deploy.tar.gz` tới các máy đích. Trên mỗi máy, giải nén và vào thư mục bộ cài:

```bash
tar -xzf network-monitor-deploy.tar.gz
cd network-monitor-deploy
```

Các lệnh cài đặt bên dưới cần uv trên máy đích và kết nối tới nguồn tải dependency. Bộ cài này chưa chứa các Wheel dependency để cài offline. Lệnh console `networkmonitor` là CLI của **Agent**; Admin chạy bằng `python -m network_monitor.admin`.

### Cài Admin từ Wheel

Trên máy quản trị, chạy từ thư mục bộ cài đã giải nén:

```bash
NM_ADMIN_DIR="$HOME/.local/share/network-monitor"
mkdir -p "$NM_ADMIN_DIR/config" "$NM_ADMIN_DIR/logs"

uv venv --python 3.12 "$NM_ADMIN_DIR/.venv"
uv pip install --python "$NM_ADMIN_DIR/.venv/bin/python" \
    --requirement runtime-requirements.txt \
    networkmonitor-0.1.0-py3-none-any.whl

cp config/admin.toml config/hosts.toml "$NM_ADMIN_DIR/config/"
```

Chỉnh địa chỉ lắng nghe, danh sách host và log trong các file vừa sao chép. Sau đó chạy Admin trong terminal tương tác:

```bash
cd "$NM_ADMIN_DIR"
"$NM_ADMIN_DIR/.venv/bin/python" -m network_monitor.admin \
    --config "$NM_ADMIN_DIR/config/admin.toml" \
    --hosts "$NM_ADMIN_DIR/config/hosts.toml" \
    --tui
```

Lệnh trên dùng thư mục cài đặt làm thư mục làm việc, nên đường dẫn log mẫu `logs/admin.log` cũng nằm tại đây. Admin TUI chạy tương tác; dự án chỉ cung cấp systemd unit cho Agent.

### Cài Agent thành systemd service

Thực hiện trên **từng máy Agent**, từ thư mục bộ cài đã giải nén. Chuẩn bị Python 3.12 có thể thực thi bởi tài khoản service. Ví dụ dưới đây dùng `/usr/bin/python3.12`; nếu Python hệ thống nằm ở vị trí khác, thay đường dẫn này bằng vị trí tương ứng. Tránh dùng interpreter nằm trong thư mục home riêng mà tài khoản service không truy cập được.

Kiểm tra Python và tạo tài khoản hệ thống ở lần cài đầu tiên:

```bash
/usr/bin/python3.12 --version
sudo useradd --system --user-group --home-dir /opt/network-monitor \
    --no-create-home --shell /usr/sbin/nologin network-monitor
```

Nếu tài khoản `network-monitor` đã tồn tại, bỏ qua lệnh `useradd`. Tạo thư mục cài đặt và môi trường Python:

```bash
sudo install -d -o root -g root -m 0755 /opt/network-monitor
sudo install -d -o root -g network-monitor -m 0750 /opt/network-monitor/config
sudo install -d -o network-monitor -g network-monitor -m 0750 /opt/network-monitor/logs

NM_UV_BIN="$(command -v uv)"
sudo "$NM_UV_BIN" venv --python /usr/bin/python3.12 /opt/network-monitor/.venv
sudo "$NM_UV_BIN" pip install --python /opt/network-monitor/.venv/bin/python \
    --requirement runtime-requirements.txt \
    networkmonitor-0.1.0-py3-none-any.whl

sudo install -o root -g network-monitor -m 0640 \
    config/agent.toml /opt/network-monitor/config/agent.toml
sudoedit /opt/network-monitor/config/agent.toml
```

Trong file cấu hình vừa cài, đặt ID riêng cho máy, IPv4/cổng Admin và đường dẫn log tuyệt đối:

```toml
[logging]
level = "INFO"
file = "/opt/network-monitor/logs/agent.log"
```

Thay khối `[logging]` hiện có bằng nội dung trên. Kiểm tra quyền và chạy thử một snapshot bằng tài khoản service:

```bash
sudo -u network-monitor test -r /opt/network-monitor/config/agent.toml
sudo -u network-monitor test -w /opt/network-monitor/logs
sudo -u network-monitor /opt/network-monitor/.venv/bin/python \
    -m network_monitor.agent \
    --config /opt/network-monitor/config/agent.toml --once --json
```

Cài [service unit có sẵn](deploy/systemd/network-monitor-agent.service), kiểm tra và bật khởi động cùng hệ thống:

```bash
sudo install -o root -g root -m 0644 \
    deploy/systemd/network-monitor-agent.service \
    /etc/systemd/system/network-monitor-agent.service

sudo systemd-analyze verify /etc/systemd/system/network-monitor-agent.service
sudo systemctl daemon-reload
sudo systemctl enable --now network-monitor-agent
systemctl status network-monitor-agent --no-pager
```

Service chạy bằng tài khoản `network-monitor`, dùng `/opt/network-monitor` làm thư mục làm việc và tự khởi động lại khi tiến trình lỗi (`Restart=on-failure`). Nếu Admin chưa sẵn sàng, Agent vẫn chạy và tự thử kết nối lại. Dừng có chủ đích bằng `systemctl stop` sẽ giữ service ở trạng thái dừng.

### Vận hành và kiểm tra sau deployment

| Thao tác | Lệnh trên máy Agent |
|---|---|
| Xem log service | `sudo journalctl -u network-monitor-agent -f` |
| Xem log ứng dụng | `sudo tail -f /opt/network-monitor/logs/agent.log` |
| Dừng | `sudo systemctl stop network-monitor-agent` |
| Chạy lại | `sudo systemctl start network-monitor-agent` |
| Khởi động lại sau khi sửa cấu hình | `sudo systemctl restart network-monitor-agent` |
| Tắt tự khởi động và dừng service | `sudo systemctl disable --now network-monitor-agent` |

Sau khi triển khai, xác nhận từng Agent xuất hiện `ONLINE` và có dữ liệu `FRESH` trên Admin. Thử mở dashboard và bảng tiến trình, dừng rồi chạy lại một Agent để quan sát `OFFLINE`/`STALE` và quá trình phục hồi. Không chạy Agent thủ công đồng thời với service nếu cùng sử dụng một ID.

Nếu systemd không thực thi được Python, kiểm tra `/opt/network-monitor/.venv/bin/python --version` bằng tài khoản `network-monitor`. Khi interpreter trỏ vào thư mục home không truy cập được, tạo lại venv bằng Python hệ thống có quyền truy cập phù hợp.

### Kiểm tra mã nguồn trước khi phát hành

Chạy trong thư mục gốc dự án:

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest -x --tb=short --cov=network_monitor --cov-report=term-missing
git diff --check
uv build
```

Có thể chạy riêng kiểm thử tích hợp bằng `uv run pytest tests/integration`. Kết quả kiểm thử cục bộ cần được bổ sung bằng việc kiểm tra kết nối, quyền truy cập và service trên các máy triển khai thực tế.

# Network Monitor — Phase 01: Project Initialization

## 1. Tổng quan dự án

Network Monitor là ứng dụng giám sát nhiều máy chủ Linux theo thời gian thực, sử dụng giao diện TUI lấy cảm hứng từ btop.

- Khi khởi động, Admin hiển thị danh sách các máy đã đăng ký giám sát và trạng thái tổng quan của từng máy.
- Sử dụng phím mũi tên để điều hướng, Enter để xem chi tiết máy được chọn.
- Nhấn `q` để quay lại danh sách hoặc thoát chương trình nếu đang ở màn hình chính.
- Dữ liệu được thu thập và cập nhật theo thời gian thực.

## 2. Technology Stack

| Công nghệ | Mục đích |
|---|---|
| Python 3.12 | Ngôn ngữ lập trình |
| uv | Quản lý project và dependencies |
| Textual | Xây dựng TUI |
| psutil | Thu thập thông số hệ thống |
| TCP Socket | Giao tiếp Admin – Agent |
| Multithreading | Xử lý nhiều kết nối đồng thời |
| JSON | Định dạng dữ liệu truyền tải |
| Length-Prefixed Framing | Phân tách message trong TCP stream |
| TOML | Quản lý cấu hình |
| Logging | Ghi nhật ký |
| pytest, pytest-cov | Kiểm thử |
| Ruff | Lint và format |
| systemd | Triển khai Agent dưới dạng Linux Service |
| Git | Quản lý mã nguồn |

Không sử dụng HTTP API, FastAPI, Flask, WebSocket hoặc database trong phạm vi thiết kế hiện tại.

## 3. Kiến trúc hệ thống

Sử dụng kiến trúc Client–Server:

- **Admin Monitor (TCP Server):** Chạy trên máy Linux của quản trị viên, tiếp nhận dữ liệu, quản lý Agent và hiển thị TUI.
- **Monitoring Agent (TCP Client):** Chạy trên từng máy Linux được giám sát, thu thập thông số hệ thống và chủ động kết nối tới Admin.
- **Common:** Chứa giao thức truyền tin, cấu hình và các cấu trúc dữ liệu dùng chung.

Admin và Agent được phát triển trong cùng một Python project.

## 4. Cấu trúc dự án hiện tại

```text
NetworkMonitor/
├── config/
│   ├── admin.toml
│   ├── agent.toml
│   └── hosts.toml
├── src/
│   └── network_monitor/
│       ├── __init__.py
│       ├── admin/
│       │   └── __init__.py
│       ├── agent/
│       │   └── __init__.py
│       ├── common/
│       │   └── __init__.py
│       └── tui/
│           └── __init__.py
├── tests/
│   └── test_environment.py
├── deploy/
├── docs/
├── logs/
├── .gitignore
├── .python-version
├── pyproject.toml
├── uv.lock
└── README.md
```

Dependencies đã cài đặt:

```bash
uv add psutil textual
uv add --dev pytest pytest-cov ruff textual-dev
```

## 5. Môi trường triển khai

- Admin: Máy thật chạy Linux.
- Agent 01: Máy ảo Ubuntu Server, ID `server-01`.
- Agent 02: Máy ảo Ubuntu Server, ID `server-02`.
- Cả hai máy ảo sử dụng NAT và DHCP mặc định.
- Không sử dụng Host-only, Bridged Adapter, Port Forwarding hoặc IP tĩnh.
- Admin lắng nghe tại `0.0.0.0:9000`.
- Agent kết nối tới địa chỉ IP thực tế của máy Admin.
- Hai máy ảo có thể cùng mang IP `10.0.2.15`.
- Sử dụng Agent ID làm định danh duy nhất, không sử dụng IP để định danh.
- IP của Agent sẽ được tự động thu thập và gửi về Admin.

Đã kiểm tra thành công kết nối từ máy ảo tới Admin bằng lệnh:

```bash
uv run python -m http.server 9000 --bind 0.0.0.0 --directory "$(mktemp -d)"
```

HTTP Server chỉ được sử dụng để kiểm tra kết nối mạng, không phải thành phần của kiến trúc chính thức.

## 6. Cấu hình hệ thống

### config/admin.toml

```toml
[server]
host = "0.0.0.0"
port = 9000
max_connections = 32
backlog = 32

[monitor]
heartbeat_timeout = 10.0
history_size = 120

[tui]
refresh_interval = 1.0

[logging]
level = "INFO"
file = "logs/admin.log"
```

### config/agent.toml

```toml
[agent]
id = "server-01"
name = "Ubuntu Server 01"

[server]
host = "<ADMIN_IP>"
port = 9000

[collector]
interval = 1.0

[connection]
heartbeat_interval = 3.0
reconnect_interval = 5.0
connect_timeout = 5.0

[logging]
level = "INFO"
file = "logs/agent.log"
```

Thay `<ADMIN_IP>` bằng IP thực tế của Admin. Agent thứ hai sử dụng cấu hình tương tự nhưng có ID `server-02` và name `Ubuntu Server 02`.

### config/hosts.toml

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

Không lưu trường `address` trong `hosts.toml`.

## 7. Lộ trình phát triển

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| 01 | Project Initialization | Completed |
| 02 | System Metrics Collector | Next |
| 03 | TCP Socket & Protocol | Pending |
| 04 | Multi-Agent System | Pending |
| 05 | TUI — Server Overview | Pending |
| 06 | TUI — Server Detail | Pending |
| 07 | Deployment & Testing | Pending |
| 08 | Documentation & Report | Pending |

## 8. Kết quả giai đoạn 1

- [x] Khởi tạo Python project bằng uv.
- [x] Cài đặt Python 3.12 và toàn bộ dependencies.
- [x] Xây dựng cấu trúc thư mục.
- [x] Thiết lập các file cấu hình TOML.
- [x] Thiết lập Git và .gitignore.
- [x] Khởi tạo hai máy ảo Linux.
- [x] Kiểm tra kết nối NAT và TCP cổng 9000.
- [x] Kiểm tra môi trường psutil.
- [x] Kiểm tra Textual Demo.
- [x] Hoàn thành 7 environment unit tests.
- [x] Kiểm tra mã nguồn bằng Ruff.
- [x] Hoàn thành Git commit khởi tạo.

Trạng thái: **Phase 01 — Completed (100%)**, theo xác nhận của người triển khai.

Chưa triển khai System Metrics Collector, TCP Socket Protocol, Multi-Agent và TUI chính thức.

## 9. Giai đoạn tiếp theo — System Metrics Collector

Xây dựng các module thu thập thông số hệ thống trong `src/network_monitor/agent/collector/`.

```text
collector/
├── __init__.py
├── system.py
├── cpu.py
├── memory.py
├── disk.py
├── network.py
├── process.py
└── collector.py
```

Dữ liệu cần thu thập:

| Module | Dữ liệu |
|---|---|
| system.py | Hostname, OS, Kernel, IP, Uptime |
| cpu.py | CPU Usage, Per-core Usage, Frequency, Load Average |
| memory.py | RAM, Swap, Available Memory |
| disk.py | Disk Usage, Partitions, Read/Write Speed |
| network.py | Network Interfaces, Upload/Download Speed |
| process.py | PID, Name, CPU, RAM, Status |
| collector.py | Tổng hợp dữ liệu thành System Metrics Snapshot |

Yêu cầu:

- Sử dụng dữ liệu thực tế từ hệ điều hành Linux thông qua psutil.
- Thu thập dữ liệu theo chu kỳ 1 giây.
- Tính toán tốc độ Disk I/O và Network I/O dựa trên chênh lệch bộ đếm theo thời gian.
- Chuẩn hóa dữ liệu để có thể serialize thành JSON.
- Xử lý exception khi không thể truy cập thông tin hệ thống hoặc process.
- Kiểm thử bằng pytest và đối chiếu thông số với btop.
- Giữ nguyên cấu trúc project và các cấu hình đã thống nhất.
- Chưa triển khai TCP Socket hoặc TUI trong giai đoạn này.

**Mục tiêu đầu ra:** Một System Metrics Collector hoàn chỉnh, có khả năng tạo snapshot thông số hệ thống Linux mỗi giây, sẵn sàng tích hợp vào giao thức TCP Socket ở giai đoạn 3.
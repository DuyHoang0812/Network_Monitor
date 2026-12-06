# Network Monitor — Phase 02: System Metrics Collector

## 1. Tổng quan giai đoạn

Phase 02 tập trung xây dựng System Metrics Collector trên Monitoring Agent, có khả năng thu thập thông số hệ thống Linux theo thời gian thực bằng psutil.

Collector hoạt động độc lập, chưa phụ thuộc vào TCP Socket, Admin Server hoặc Textual TUI.

Mục tiêu:

- Thu thập đầy đủ thông số hệ thống Linux.
- Tạo System Metrics Snapshot theo chu kỳ 1 giây.
- Chuẩn hóa dữ liệu để truyền tải dưới dạng JSON.
- Xử lý lỗi, quản lý baseline và bảo đảm hoạt động ổn định.
- Chuẩn bị dữ liệu cho TCP Socket Protocol ở Phase 03.

## 2. Technology Stack

Giữ nguyên Technology Stack đã thống nhất trong Phase 01.

| Công nghệ | Mục đích |
|---|---|
| Python 3.12 | Ngôn ngữ lập trình |
| uv | Quản lý project và dependencies |
| psutil | Thu thập thông số hệ thống |
| dataclasses | Xây dựng cấu trúc dữ liệu |
| JSON | Serialize System Metrics Snapshot |
| TOML, tomllib | Quản lý và đọc cấu hình |
| argparse | Xây dựng Agent CLI |
| threading.Event | Điều khiển dừng Collector |
| time.monotonic | Điều phối chu kỳ và tính tốc độ I/O |
| Logging | Ghi nhật ký và xử lý lỗi |
| pytest, pytest-cov | Unit Test, Integration Test và Coverage |
| Ruff | Lint và format |

Không bổ sung dependency mới trong Phase 02.

## 3. Cấu trúc dự án hiện tại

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
│       │   ├── __init__.py
│       │   ├── __main__.py
│       │   └── collector/
│       │       ├── __init__.py
│       │       ├── _support.py
│       │       ├── system.py
│       │       ├── cpu.py
│       │       ├── memory.py
│       │       ├── disk.py
│       │       ├── network.py
│       │       ├── process.py
│       │       └── collector.py
│       ├── common/
│       │   ├── __init__.py
│       │   ├── config.py
│       │   └── models.py
│       └── tui/
│           └── __init__.py
├── tests/
│   ├── conftest.py
│   ├── test_environment.py
│   ├── test_config.py
│   ├── test_models.py
│   ├── test_agent_cli.py
│   ├── collector/
│   │   ├── test_system.py
│   │   ├── test_cpu.py
│   │   ├── test_memory.py
│   │   ├── test_disk.py
│   │   ├── test_network.py
│   │   ├── test_process.py
│   │   ├── test_collector.py
│   │   └── test_support.py
│   └── integration/
│       └── test_agent_runtime.py
├── scripts/
│   └── validate_phase02.py
├── docs/
│   └── phase-02.md
├── deploy/
├── logs/
├── .gitignore
├── .python-version
├── pyproject.toml
├── uv.lock
└── README.md
```

## 4. Kiến trúc System Metrics Collector

```text
Linux Operating System
         │
       psutil
         │
         ├── System Collector
         ├── CPU Collector
         ├── Memory Collector
         ├── Disk Collector
         ├── Network Collector
         └── Process Collector
                  │
         SystemMetricsCollector
                  │
         SystemMetricsSnapshot
                  │
           JSON Serialization
                  │
          Callback / Agent CLI
                  │
        TCP Client (Phase 03)
```

Mỗi collector chịu trách nhiệm thu thập một nhóm thông số riêng biệt.

SystemMetricsCollector tổng hợp dữ liệu từ các collector thành phần thành một snapshot hoàn chỉnh và chuyển snapshot cho callback hoặc Agent CLI.

Collector không phụ thuộc vào tầng giao tiếp mạng và giao diện người dùng.

## 5. Các module đã triển khai

| Module | Chức năng |
|---|---|
| system.py | Hostname, OS, Kernel, Architecture, IP, Boot Time, Uptime |
| cpu.py | CPU Usage, Per-core Usage, Core Count, Frequency, Load Average |
| memory.py | RAM, Available Memory, Cache, Buffer, Swap |
| disk.py | Disk Partitions, Filesystem Usage, Disk I/O, Read/Write Speed |
| network.py | Network Interfaces, IP, MAC, Link Speed, Upload/Download Speed |
| process.py | Full Process List, PID, CPU, RAM, Status, Username, Threads, Top Processes |
| collector.py | Tổng hợp metrics, quản lý baseline, chu kỳ thu thập và callback |
| _support.py | Các hàm hỗ trợ dùng chung, xử lý counter và tính tốc độ |
| common/models.py | Data Models và JSON Serialization |
| common/config.py | Đọc và kiểm tra cấu hình TOML |
| agent/__main__.py | Agent CLI, Logging, Signal Handling và Graceful Shutdown |

## 6. System Metrics Snapshot

SystemMetricsSnapshot sử dụng dataclasses và có cấu trúc tổng quát:

```text
SystemMetricsSnapshot
├── schema_version = 1
├── agent_id
├── agent_name
├── timestamp
├── system
├── cpu
├── memory
│   ├── ram
│   └── swap
├── disk
│   ├── partitions
│   ├── io
│   └── devices
├── network
│   ├── interfaces
│   ├── totals
│   └── primary_interface
├── processes
│   ├── items
│   ├── process statistics
│   ├── top_cpu
│   └── top_memory
└── collection_errors
```

Các phương thức hỗ trợ:

```python
snapshot.to_dict()
snapshot.to_json()
```

Quy ước dữ liệu:

- Schema version: 1.
- Timestamp: UTC theo ISO 8601.
- Dung lượng: bytes.
- Tốc độ Disk và Network I/O: bytes/second.
- Tần số CPU: MHz.
- Dữ liệu không khả dụng: None trong Python, null trong JSON.
- Không xuất NaN hoặc Infinity.
- Không sử dụng dữ liệu giả lập trong production.
- Giữ cấu trúc snapshot nhất quán giữa các lần thu thập.
- Thu thập toàn bộ Process List để phục vụ TUI ở Phase 06.

## 7. Cơ chế thu thập dữ liệu

SystemMetricsCollector hỗ trợ:

- Thu thập một snapshot.
- Thu thập liên tục theo interval cấu hình.
- Chuyển snapshot cho callback.
- Dừng an toàn bằng threading.Event.
- Quản lý baseline giữa các chu kỳ.
- Xử lý exception độc lập cho từng collector.
- Ghi nhận lỗi trong collection_errors.

Chu kỳ thu thập mặc định là 1 giây.

Tốc độ Disk I/O và Network I/O được tính bằng công thức:

```text
speed = (current_bytes - previous_bytes) / elapsed_time
```

Elapsed time được xác định bằng time.monotonic().

Các cơ chế đã triển khai:

- CPU sampling không blocking.
- Baseline riêng cho Disk, Network và Process.
- Xử lý counter reset.
- Xử lý thiết bị và interface xuất hiện hoặc biến mất.
- Xử lý PID reuse bằng PID và create time.
- Dọn dẹp baseline của process đã kết thúc.
- Không tạo thread mới cho mỗi snapshot.
- Không chạy dồn các chu kỳ bị trễ.
- Không tạo tốc độ âm hoặc tốc độ giả.
- Không làm dừng toàn bộ Collector khi một thành phần gặp lỗi.
- Graceful shutdown thông qua SIGINT và Ctrl+C.

## 8. Cấu hình hệ thống

Giữ nguyên các file cấu hình từ Phase 01.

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

Agent thứ hai sử dụng:

```toml
[agent]
id = "server-02"
name = "Ubuntu Server 02"
```

Các section server và connection được giữ lại để sử dụng trong Phase 03 nhưng chưa thực hiện kết nối mạng.

Agent ID là định danh duy nhất của máy được giám sát, không sử dụng IP hoặc MAC address để định danh.

## 9. Môi trường triển khai

- Admin: Máy thật chạy Linux.
- Agent 01: Máy ảo Ubuntu Server, ID server-01.
- Agent 02: Máy ảo Ubuntu Server, ID server-02.
- Máy ảo sử dụng NAT và DHCP mặc định.
- Không sử dụng Host-only, Bridged Adapter, Port Forwarding hoặc IP tĩnh.
- Hai máy ảo có thể cùng mang IP 10.0.2.15.
- Python 3.12 và dependencies được quản lý bằng uv.
- Mã nguồn được chuyển từ máy Admin sang máy ảo.
- Collector đã được người triển khai xác nhận chạy và hiển thị thông số liên tục trên máy ảo.

Trong Phase 02, Agent hoạt động độc lập và chưa gửi dữ liệu về Admin.

## 10. Hướng dẫn chạy Agent

### Cài đặt uv trên Ubuntu

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv python install 3.12
```

### Cài đặt dependencies

```bash
cd ~/NetworkMonitor
uv sync --locked
```

### Thu thập liên tục

```bash
uv run python -m network_monitor.agent \
    --config config/agent.toml
```

### Thu thập một snapshot

```bash
uv run python -m network_monitor.agent \
    --config config/agent.toml --once
```

### Xuất một JSON snapshot

```bash
uv run python -m network_monitor.agent \
    --config config/agent.toml --once --json
```

### Xuất JSON Lines liên tục

```bash
uv run python -m network_monitor.agent \
    --config config/agent.toml --json
```

### Kiểm tra Logging

```bash
tail -f logs/agent.log
```

Nhấn Ctrl+C để dừng Agent an toàn.

## 11. Testing & Validation

Codex đã thực hiện kiểm thử, phân tích lỗi, sửa mã nguồn và chạy lại toàn bộ test suite trên máy Linux phát triển.

### Kết quả kiểm thử

| Test Category | Total | Passed | Failed |
|---|---:|---:|---:|
| Environment Phase 01 | 7 | 7 | 0 |
| Unit Phase 02 | 110 | 110 | 0 |
| Integration Tests | 7 | 7 | 0 |
| Tổng | 124 | 124 | 0 |

### Code Quality

| Hạng mục | Kết quả |
|---|---|
| Ruff check | Passed |
| Ruff format check | Passed |
| Git diff check | Passed |
| Files formatted | 36 |
| Code coverage | 99,85% |
| Statements covered | 686/687 |
| Repeated full-suite testing | 20/20 Passed |
| SIGINT verification | 40 lần kiểm tra thành công |

Không thay đổi schema snapshot hoặc bổ sung dependency mới.

### Các lỗi đã phát hiện và sửa

| ID | Module | Vấn đề | Giải pháp |
|---|---|---|---|
| 01 | _support.py | Tốc độ NaN hoặc 0 giả | Kiểm tra elapsed time hữu hạn và hợp lệ |
| 02 | config.py | Chấp nhận cấu hình thiếu interval | Bắt buộc khai báo interval |
| 03 | system.py | Boot time không phục hồi sau lỗi | Thử đọc lại thay vì cache None |
| 04 | collector.py | Section snapshot trở thành None | Giữ model mặc định và ghi nhận lỗi |
| 05 | __main__.py | SIGINT có thể gây deadlock | Signal handler chỉ đặt cờ, không thao tác khóa |

Tất cả các lỗi đã được sửa và có regression tests tương ứng.

## 12. Runtime & Performance

Kết quả benchmark thực tế trên máy Linux phát triển với interval 1 giây:

| Chỉ số | Kết quả |
|---|---:|
| Runtime | 300,0006 giây |
| Tổng số snapshot | 299 |
| Interval trung bình | 0,999938 giây |
| Collection duration trung bình | 112,45 ms |
| Collection duration tối thiểu | 86,7 ms |
| Collection duration tối đa | 203,1 ms |
| Collection duration P95 | 129,4 ms |
| Deadline bị bỏ qua | 0 |
| CPU overhead | 11,60% của một logical CPU |
| RAM tối thiểu | 21,42 MiB |
| RAM tối đa | 22,79 MiB |
| Số thread | 1 |
| JSON snapshot trung bình | 92.146 bytes |
| Snapshot có collection errors | 3 |
| Process baseline cache | 306–315 entries |

Ba snapshot có collection errors thuộc trường hợp process.exited, xảy ra khi process kết thúc trong quá trình thu thập.

Đã kiểm tra khả năng phản ánh tải CPU, RAM, Disk I/O và Process Lifecycle.

Kết quả benchmark và kiểm thử lịch sử được tổng hợp trong tài liệu này.
Hai báo cáo riêng trước đây đã được người phát triển xóa.

## 13. Ước tính lưu lượng cho Phase 03

Dựa trên kích thước JSON snapshot trung bình là 92.146 bytes và collection interval 1 giây:

| Số Agent | Lưu lượng nhận tại Admin |
|---:|---:|
| 1 | 89,99 KiB/s |
| 2 | 179,97 KiB/s |
| 4 | 359,95 KiB/s |
| 8 | 719,89 KiB/s |
| 16 | 1.439,78 KiB/s |
| 32 | 2.879,56 KiB/s |

Với hai Agent, băng thông ước tính khoảng 1,47 Mbps, chưa bao gồm TCP overhead, heartbeat và message framing.

Giữ nguyên snapshot JSON đầy đủ và interval 1 giây. Chưa cần triển khai compression hoặc delta encoding.

## 14. Known Limitations

- Chưa kiểm chứng workload mạng thực tế qua interface không phải loopback; công thức tính tốc độ đã được kiểm thử bằng mock.
- Disk I/O có thể chịu ảnh hưởng của filesystem caching.
- Disk totals phụ thuộc vào khả năng xác định topology thiết bị qua sysfs.
- Network totals có thể đếm lưu lượng qua nhiều tầng bridge, veth hoặc tunnel.
- CPU Frequency, Physical Core Count, Link Speed và một số thông số process có thể không khả dụng trên VM.
- Runtime test 5 phút chưa đủ để kết luận độ ổn định trong nhiều giờ hoặc nhiều ngày.
- CPU overhead có thể tăng trên máy có số lượng process lớn.
- Đã xác nhận Agent chạy liên tục trên máy ảo, nhưng chưa có báo cáo riêng xác minh toàn bộ 124 tests và benchmark trên từng VM.

Các giới hạn trên chưa ngăn cản việc tiếp tục triển khai Phase 03 và có thể được kiểm tra bổ sung trong giai đoạn tích hợp.

## 15. Kết quả Phase 02

- [x] Xây dựng System Information Collector.
- [x] Xây dựng CPU Collector.
- [x] Xây dựng Memory & Swap Collector.
- [x] Xây dựng Disk Collector.
- [x] Xây dựng Network Collector.
- [x] Xây dựng Process Collector.
- [x] Xây dựng Common Data Models.
- [x] Xây dựng SystemMetricsCollector.
- [x] Hoàn thành JSON Serialization.
- [x] Hoàn thành Configuration Loading.
- [x] Hoàn thành Logging và Error Handling.
- [x] Hoàn thành Standalone Agent CLI.
- [x] Hoàn thành Baseline Management.
- [x] Hoàn thành Graceful Shutdown.
- [x] Hoàn thành 124 Unit và Integration Tests.
- [x] Đạt Code Coverage 99,85%.
- [x] Hoàn thành Ruff check và format check.
- [x] Hoàn thành sửa lỗi và Regression Testing.
- [x] Hoàn thành Runtime Test 5 phút trên máy phát triển.
- [x] Cài đặt uv và triển khai Agent trên máy ảo.
- [x] Xác nhận Agent hiển thị thông số liên tục trên máy ảo.
- [x] Hoàn thành tài liệu Phase 02.
- [ ] Xác minh toàn bộ test suite trên từng máy ảo.
- [ ] Xác minh Network I/O bằng workload thực tế.
- [ ] Git commit Phase 02 nếu chưa thực hiện.

Trạng thái: **Phase 02 — Implementation & Local Testing Completed, VM Runtime Verified.**

Đủ điều kiện chuyển sang Phase 03, với các kiểm thử bổ sung được ghi nhận ở trên.

## 16. Lộ trình phát triển

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| 01 | Project Initialization | Completed |
| 02 | System Metrics Collector | Runtime Verified |
| 03 | TCP Socket & Protocol | Next |
| 04 | Multi-Agent System | Pending |
| 05 | TUI — Server Overview | Pending |
| 06 | TUI — Server Detail | Pending |
| 07 | Deployment & Testing | Pending |
| 08 | Documentation & Report | Pending |

## 17. Giai đoạn tiếp theo — TCP Socket & Protocol

Xây dựng tầng giao tiếp mạng giữa Admin Monitor và Monitoring Agent.

Kiến trúc:

```text
Ubuntu Server 01
    └── Monitoring Agent
          ├── SystemMetricsCollector
          └── TCP Client
                 │
                 │ TCP / JSON
                 │
                 ▼
         Admin TCP Server
           0.0.0.0:9000
                 ▲
                 │
                 │ TCP / JSON
                 │
Ubuntu Server 02
    └── Monitoring Agent
          ├── SystemMetricsCollector
          └── TCP Client
```

Các chức năng cần triển khai:

| Thành phần | Chức năng |
|---|---|
| TCP Server | Lắng nghe kết nối từ Agent |
| TCP Client | Chủ động kết nối tới Admin |
| Message Protocol | Chuẩn hóa cấu trúc message |
| Length-Prefixed Framing | Phân tách message trong TCP stream |
| Agent Registration | Đăng ký và xác minh Agent ID |
| Metrics Transmission | Truyền SystemMetricsSnapshot |
| Heartbeat | Kiểm tra trạng thái kết nối |
| Automatic Reconnection | Tự động kết nối lại khi mất kết nối |
| Connection Lifecycle | Quản lý vòng đời kết nối |
| Protocol Error Handling | Xử lý message không hợp lệ và lỗi mạng |

Các yêu cầu:

- Tái sử dụng toàn bộ System Metrics Collector từ Phase 02.
- Không viết lại Collector.
- Giữ nguyên SystemMetricsSnapshot schema version 1.
- Sử dụng TCP Socket thuần của Python.
- Sử dụng JSON và Length-Prefixed Framing.
- Admin lắng nghe tại 0.0.0.0:9000.
- Agent chủ động kết nối đến IP thực tế của Admin.
- Sử dụng Agent ID làm định danh duy nhất.
- Truyền snapshot theo chu kỳ mặc định 1 giây.
- Heartbeat interval mặc định 3 giây.
- Heartbeat timeout mặc định 10 giây.
- Reconnect interval mặc định 5 giây.
- Xử lý TCP partial reads, partial writes và connection loss.
- Giới hạn kích thước message và xử lý JSON không hợp lệ.
- Giữ nguyên NAT và DHCP hiện tại.
- Không sử dụng HTTP API, WebSocket hoặc database.
- Chưa triển khai Multi-Agent Management hoàn chỉnh và Textual TUI.

**Mục tiêu đầu ra:** Xây dựng thành công giao thức TCP giữa Admin và Monitoring Agent, cho phép Agent đăng ký kết nối, truyền System Metrics Snapshot liên tục, duy trì heartbeat và tự động kết nối lại khi mất kết nối. Đây là nền tảng để phát triển Multi-Agent System trong Phase 04.
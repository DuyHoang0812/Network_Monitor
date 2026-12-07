# Network Monitor — Phase 03: TCP Socket & Protocol

## 1. Tổng quan giai đoạn

Phase 03 tập trung xây dựng tầng giao tiếp mạng giữa Monitoring Agent và Admin Monitor bằng TCP Socket thuần của Python.

Monitoring Agent có khả năng chủ động kết nối đến Admin, đăng ký Agent ID, truyền toàn bộ System Metrics Snapshot theo thời gian thực, duy trì heartbeat và tự động kết nối lại khi xảy ra sự cố mạng hoặc Admin khởi động lại.

Phase 03 tái sử dụng toàn bộ System Metrics Collector đã hoàn thành trong Phase 02, không thay đổi cấu trúc dữ liệu, công thức thu thập thông số hoặc cơ chế quản lý baseline.

Mục tiêu:

- Xây dựng TCP Client và TCP Server.
- Chuẩn hóa giao thức truyền thông.
- Truyền System Metrics Snapshot qua mạng.
- Xây dựng cơ chế đăng ký Agent.
- Duy trì và kiểm tra trạng thái kết nối bằng heartbeat.
- Tự động kết nối lại khi mất kết nối.
- Hỗ trợ nhiều TCP connection đồng thời.
- Xử lý lỗi giao thức và lỗi mạng.
- Đảm bảo graceful shutdown.
- Chuẩn bị nền tảng cho Multi-Agent System ở Phase 04.

Chưa triển khai Agent Registry nghiệp vụ, Metrics Store, Historical Metrics hoặc Textual TUI.

---

## 2. Technology Stack

Giữ nguyên Technology Stack đã thống nhất trong các giai đoạn trước.

| Công nghệ | Mục đích |
|---|---|
| Python 3.12.16 | Ngôn ngữ lập trình |
| uv | Quản lý project và dependencies |
| psutil | Thu thập thông số hệ thống |
| socket | TCP Client và TCP Server |
| struct | Length-Prefixed Framing |
| select | Theo dõi trạng thái socket và nonblocking connect |
| JSON | Serialize và deserialize message |
| dataclasses | Data Models và schema validation |
| threading | Concurrent connections và network workers |
| threading.Event | Điều phối reconnect và shutdown |
| time.monotonic | Scheduling, deadline và timeout |
| TOML, tomllib | Configuration Management |
| argparse | Agent CLI và Admin CLI |
| Logging | Nhật ký hoạt động và xử lý lỗi |
| pytest, pytest-cov | Testing và Coverage |
| Ruff | Lint và format |

Không bổ sung third-party dependency mới.

Không thay đổi `uv.lock`.

Textual đã tồn tại trong dependencies nhưng chưa được sử dụng trong Phase 03.

---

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
│       │   ├── __init__.py
│       │   ├── __main__.py
│       │   └── server.py
│       ├── agent/
│       │   ├── __init__.py
│       │   ├── __main__.py
│       │   ├── client.py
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
│       │   ├── models.py
│       │   └── protocol/
│       │       └── __init__.py
│       └── tui/
│           └── __init__.py
├── tests/
│   ├── conftest.py
│   ├── test_environment.py
│   ├── test_config.py
│   ├── test_models.py
│   ├── test_agent_cli.py
│   ├── test_protocol.py
│   ├── test_network_config_cli.py
│   ├── collector/
│   │   └── ...
│   └── integration/
│       ├── test_agent_runtime.py
│       ├── test_tcp_runtime.py
│       └── test_tcp_signals.py
├── scripts/
│   ├── validate_phase02.py
│   └── validate_phase03.py
├── docs/
│   ├── phase-01.md
│   ├── phase-02.md
│   └── phase-03.md
├── deploy/
├── logs/
├── .gitignore
├── .python-version
├── pyproject.toml
├── uv.lock
└── README.md
```

Collector, Data Models, regression tests và validation script của Phase 02 được giữ nguyên.

Hai tài liệu `docs/phase-02-testing.md` và `docs/phase-02-runtime.json` đã được người phát triển chủ động xóa và không được khôi phục.

Toàn bộ kết quả Phase 03 được tổng hợp trong một tài liệu duy nhất là `docs/phase-03.md`.

---

## 4. Kiến trúc hệ thống

```text
Ubuntu Server 01
└── Monitoring Agent
    ├── SystemMetricsCollector
    ├── SystemMetricsSnapshot
    ├── Latest Snapshot Buffer
    └── TCP Client
           │
           │ TCP / JSON
           │ Length-Prefixed Framing
           │
           ▼
    Admin Monitor — Linux
    ├── TCP Server
    │   └── 0.0.0.0:9000
    ├── Connection Handlers
    ├── Registration Validation
    ├── Heartbeat Management
    ├── Protocol Validation
    └── Metrics Callback
           ▲
           │
           │ TCP / JSON
           │ Length-Prefixed Framing
           │
Ubuntu Server 02
└── Monitoring Agent
    ├── SystemMetricsCollector
    ├── SystemMetricsSnapshot
    ├── Latest Snapshot Buffer
    └── TCP Client
```

Agent chủ động thiết lập kết nối đến Admin thông qua TCP.

Admin không cần chủ động kết nối đến từng Agent và không yêu cầu các Agent giao tiếp trực tiếp với nhau.

SystemMetricsCollector hoạt động độc lập với tầng network.

TCP Server cung cấp callback nhận dữ liệu đã được xác minh để phục vụ Phase 04.

---

## 5. Các module đã triển khai

| Module | Chức năng |
|---|---|
| `common/protocol/__init__.py` | Message Protocol, Encoding, Decoding, Framing, Schema Validation |
| `common/config.py` | AgentConfig, ConnectionConfig, Admin Configuration, Hosts Loader |
| `agent/client.py` | TCP Client, Registration, Metrics Transmission, Heartbeat, Reconnect, Latest Buffer |
| `agent/__main__.py` | Standalone CLI, Network Mode, Signal Handling |
| `admin/server.py` | TCP Server, Accept Loop, Connection Handling, Registration, Allowlist, Callback |
| `admin/__main__.py` | Admin CLI, Logging, Graceful Shutdown |
| `tests/test_protocol.py` | Protocol, Codec, Framing và Validation Tests |
| `tests/test_network_config_cli.py` | Configuration, CLI và Signal Tests |
| `tests/integration/test_tcp_runtime.py` | TCP Integration, Recovery, Multiple Connections và Failure Isolation |
| `tests/integration/test_tcp_signals.py` | SIGINT và SIGTERM Testing bằng subprocess |
| `scripts/validate_phase03.py` | Runtime Benchmark và Admin Restart Validation |

---

## 6. TCP Message Protocol

Giao thức truyền thông sử dụng JSON UTF-8 với message envelope thống nhất.

```json
{
  "protocol_version": 1,
  "type": "metrics",
  "agent_id": "server-01",
  "timestamp": "2026-12-06T10:00:00Z",
  "payload": {}
}
```

Các trường:

| Field | Ý nghĩa |
|---|---|
| protocol_version | Phiên bản giao thức truyền thông |
| type | Loại message |
| agent_id | Định danh duy nhất của Agent |
| timestamp | Thời điểm tạo message theo UTC ISO 8601 |
| payload | Nội dung message |

Quy ước:

- Protocol version: 1.
- System Metrics Snapshot schema version: 1.
- Protocol version và snapshot schema version độc lập với nhau.
- Timestamp sử dụng UTC.
- JSON sử dụng UTF-8.
- Không chấp nhận NaN, Infinity hoặc numeric overflow.
- Không sử dụng IP address hoặc MAC address làm định danh.
- Không hỗ trợ message thực thi command từ xa.

### Message Types

| Message Type | Hướng truyền | Chức năng |
|---|---|---|
| register | Agent → Admin | Đăng ký Agent |
| register_ack | Admin → Agent | Phản hồi đăng ký |
| metrics | Agent → Admin | Truyền System Metrics Snapshot |
| heartbeat | Agent → Admin | Kiểm tra trạng thái kết nối |
| heartbeat_ack | Admin → Agent | Xác nhận heartbeat |
| disconnect | Agent → Admin | Thông báo ngắt kết nối chủ động |
| error | Admin → Agent | Thông báo lỗi giao thức |

---

## 7. Length-Prefixed Framing

TCP là byte-stream protocol, không đảm bảo ranh giới giữa các message.

Phase 03 sử dụng Length-Prefixed Framing để phân tách message trong TCP stream.

```text
+----------------------+-------------------------+
| Payload Length       | JSON Payload            |
| 4 bytes              | N bytes                 |
+----------------------+-------------------------+
```

Header:

- Kích thước 4 bytes.
- Unsigned integer.
- Big-endian byte order.
- Biểu diễn số byte của JSON payload sau khi UTF-8 encoding.
- Không bao gồm kích thước header.

Sử dụng:

```python
struct.pack("!I", payload_length)
struct.unpack("!I", header)
```

Giới hạn mặc định:

```text
Maximum payload size = 16 MiB
                     = 16,777,216 bytes
```

Các cơ chế đã triển khai:

- Xử lý partial header.
- Xử lý partial payload.
- Xử lý nhiều frame liên tiếp.
- Sử dụng sendall() để xử lý partial writes.
- recv_exact() đọc dữ liệu theo chunk tối đa 64 KiB.
- Kiểm tra kích thước trước khi đọc payload.
- Phát hiện EOF.
- Absolute deadline cho toàn bộ frame.
- Đóng connection khi timeout giữa frame.
- Không tiếp tục parse stream đã mất đồng bộ.
- Không tạo unbounded buffer.
- Từ chối frame rỗng hoặc vượt quá giới hạn.

---

## 8. Agent Registration

Agent phải đăng ký thành công trước khi được phép gửi metrics hoặc heartbeat.

### Registration Message

```json
{
  "protocol_version": 1,
  "type": "register",
  "agent_id": "server-01",
  "timestamp": "2026-12-06T10:00:00Z",
  "payload": {
    "agent_name": "Ubuntu Server 01",
    "hostname": "ubuntu-server",
    "schema_version": 1
  }
}
```

### Registration Acknowledgement

```json
{
  "protocol_version": 1,
  "type": "register_ack",
  "agent_id": "server-01",
  "timestamp": "2026-12-06T10:00:00Z",
  "payload": {
    "accepted": true
  }
}
```

### Quy trình đăng ký

```text
TCP Connection
       |
       v
Send Registration
       |
       v
Validate Protocol
       |
       v
Validate Agent ID
       |
       v
Check Allowlist
       |
       v
Check Duplicate Session
       |
       v
Registration ACK
       |
       v
Start Metrics Transmission
```

Admin tải danh sách Agent ID được bật từ `config/hosts.toml`.

Các cơ chế đã triển khai:

- Agent ID validation.
- Agent allowlist.
- Registration timeout.
- Registration acknowledgement.
- Duplicate Agent ID detection.
- Protocol version validation.
- Snapshot schema version validation.
- ID consistency trên toàn bộ connection.
- Thread-safe registration.
- Socket ownership validation khi cleanup.

Connection mới sử dụng Agent ID đang hoạt động sẽ bị từ chối.

Sau khi connection cũ đóng hoặc timeout, Agent có thể đăng ký lại.

Allowlist chỉ có chức năng xác minh Agent ID được phép kết nối, không phải cơ chế authentication bảo mật.

---

## 9. System Metrics Transmission

Agent gửi toàn bộ SystemMetricsSnapshot từ Phase 02.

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

Snapshot được chuyển thành dictionary bằng interface hiện có:

```python
snapshot.to_dict()
```

Sau đó được đóng gói trong payload của metrics message.

Yêu cầu được bảo toàn:

- Schema version 1.
- Full process list.
- CPU, RAM, Disk và Network metrics.
- Collection errors.
- Các trường nullable.
- Công thức thu thập metrics.
- Baseline management.
- Collection interval mặc định 1 giây.

Admin kiểm tra cấu trúc payload theo annotations của dataclasses hiện có.

Agent ID trong envelope, snapshot và registered connection phải nhất quán.

Không sử dụng compression, delta encoding hoặc summary-only metrics.

---

## 10. Collector Integration và Snapshot Buffer

SystemMetricsCollector được giữ nguyên và tích hợp với TCP Client thông qua callback.

```text
SystemMetricsCollector
          |
          v
SystemMetricsSnapshot
          |
          v
client.submit(snapshot)
          |
          v
Latest Snapshot Buffer
          |
          v
TCP Client Worker
          |
          v
Admin TCP Server
```

CLI sử dụng interface:

```python
collector.run(client.submit, stop_event)
```

Latest Snapshot Buffer chỉ giữ snapshot mới nhất đang chờ gửi.

Tối đa tồn tại một pending snapshot và một snapshot đang được encode hoặc gửi.

Khi network bị gián đoạn:

- Collector tiếp tục thu thập thông số.
- Không reset baseline.
- Snapshot mới thay thế snapshot cũ đang chờ.
- Không tạo backlog vô hạn.
- Không gửi lại toàn bộ lịch sử sau reconnect.
- Ưu tiên dữ liệu mới nhất.

Cơ chế này giúp duy trì tính thời gian thực và giới hạn mức sử dụng bộ nhớ.

Client cung cấp diagnostics:

- Snapshots collected.
- Snapshots sent.
- Snapshots dropped.
- Connection attempts.
- Reconnection attempts.
- Heartbeat counters.

Các thông số trên phục vụ transport validation, chưa phải Metrics Store của Phase 04.

---

## 11. TCP Client

TCP Client được triển khai tại:

```text
src/network_monitor/agent/client.py
```

Chức năng:

- Chủ động kết nối đến Admin.
- Registration và registration acknowledgement.
- Truyền System Metrics Snapshot.
- Gửi heartbeat.
- Nhận heartbeat acknowledgement.
- Phát hiện connection loss.
- Automatic reconnect.
- Latest snapshot buffering.
- Socket cleanup.
- Graceful shutdown.

Client sử dụng một network worker gửi dữ liệu và một receiver worker nhận ACK trong connection đã đăng ký.

Mỗi socket chỉ có một writer để tránh frame interleaving.

Client không tạo thread mới cho mỗi snapshot hoặc heartbeat.

Client hiện hỗ trợ địa chỉ IPv4 dạng số, chưa hỗ trợ hostname, DNS hoặc IPv6.

---

## 12. TCP Server

TCP Server được triển khai tại:

```text
src/network_monitor/admin/server.py
```

Địa chỉ mặc định:

```text
0.0.0.0:9000
```

Chức năng:

- Bind và listen TCP socket.
- Accept connection.
- Quản lý connection ở tầng transport.
- Registration validation.
- Agent allowlist.
- Duplicate Agent ID detection.
- Receive và decode message.
- Full snapshot validation.
- Heartbeat acknowledgement.
- Connection timeout detection.
- Protocol error isolation.
- Graceful shutdown.

Server sử dụng accept thread và bounded thread-per-connection.

Giới hạn mặc định:

| Configuration | Value |
|---|---:|
| Maximum connections | 32 |
| Listen backlog | 32 |
| Maximum message size | 16 MiB |

Giới hạn 32 connections là cấu hình transport mặc định, không phải kết quả benchmark với 32 Agent.

Đã kiểm thử hai Agent kết nối đồng thời bằng TCP thật trong integration tests.

Server cung cấp interface:

```python
TCPServer(config, allowed_ids, on_metrics)
```

Callback:

```python
on_metrics(envelope)
```

Callback nhận metrics envelope đã được xác minh.

Callback chạy trên session thread và cần hoàn thành nhanh, không thực hiện blocking operation kéo dài.

Đây là điểm tích hợp chính cho Multi-Agent System ở Phase 04.

---

## 13. Heartbeat và Timeout

Heartbeat hoạt động độc lập với metrics transmission.

| Configuration | Default |
|---|---:|
| Collection interval | 1 giây |
| Heartbeat interval | 3 giây |
| Heartbeat timeout | 10 giây |
| Connect timeout | 5 giây |
| Registration timeout | 5 giây |
| Reconnect interval | 5 giây |
| Socket I/O timeout phía Admin | 1 giây |

Quy trình:

```text
Agent                  Admin
  |                      |
  |------ heartbeat ---->|
  |                      |
  |<--- heartbeat_ack ---|
  |                      |
  |------ metrics ------>|
  |                      |
```

Admin cập nhật heartbeat deadline khi nhận heartbeat hợp lệ.

Metrics message không thay thế heartbeat và không gia hạn heartbeat deadline.

Client theo dõi thời điểm nhận heartbeat acknowledgement.

Timeout và scheduling sử dụng `time.monotonic()` thay vì timestamp của máy từ xa.

Khi vượt quá timeout, connection được đóng và Agent thực hiện reconnect.

---

## 14. Automatic Reconnection và Connection Lifecycle

Connection lifecycle:

```text
DISCONNECTED
      |
      v
CONNECTING
      |
      v
REGISTERING
      |
      v
CONNECTED
      |
      | Connection lost
      |
      v
DISCONNECTED
```

Khi dừng chương trình:

```text
STOPPING
    |
    v
Socket Cleanup
    |
    v
STOPPED
```

Các trường hợp đã xử lý:

- Admin chưa khởi động.
- Connection refused.
- Connection reset.
- Broken pipe.
- Unexpected EOF.
- Socket timeout.
- Registration failure.
- Heartbeat timeout.
- Admin shutdown.
- Admin restart.

Mỗi lần reconnect:

1. Giải phóng socket cũ.
2. Chờ reconnect interval.
3. Tạo socket mới.
4. Thiết lập TCP connection.
5. Đăng ký lại Agent ID.
6. Chờ registration acknowledgement.
7. Khôi phục metrics transmission.

Reconnect delay sử dụng threading.Event để có thể dừng ngay khi nhận shutdown request.

Không reset Collector hoặc baseline khi reconnect.

---

## 15. Cấu hình hệ thống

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
heartbeat_timeout = 10.0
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

Các cấu hình network còn lại tương tự Agent 01.

`<ADMIN_IP>` phải được thay bằng địa chỉ IPv4 thực tế của máy Admin mà máy ảo có thể truy cập.

### config/admin.toml

Các thông số chính được sử dụng:

| Section | Configuration | Default |
|---|---|---|
| server | Bind address | 0.0.0.0 |
| server | Port | 9000 |
| server | max_connections | 32 |
| server | backlog | 32 |
| monitor | Heartbeat timeout | 10.0 |
| monitor | registration_timeout | 5.0 |
| monitor | io_timeout | 1.0 |
| monitor | max_message_size | 16777216 |
| logging | Level | INFO |
| logging | Log file | logs/admin.log |

Các cấu hình `monitor.history_size` và `[tui]` được giữ nguyên nhưng chưa sử dụng trong Phase 03.

### config/hosts.toml

Sử dụng danh sách Agent ID đã đăng ký từ Phase 01.

Các Agent dự kiến:

| Agent ID | Agent Name |
|---|---|
| server-01 | Ubuntu Server 01 |
| server-02 | Ubuntu Server 02 |

Chỉ những Agent được bật trong cấu hình mới thuộc allowlist.

Không sử dụng IP hoặc MAC address để phân biệt Agent.

---

## 16. Error Handling và Graceful Shutdown

ProtocolError hỗ trợ các nhóm lỗi:

- invalid_message
- unsupported_protocol
- unsupported_schema
- invalid_json
- invalid_frame
- message_too_large
- registration_required
- unexpected_message

Các lỗi transport được xử lý thông qua EOFError, OSError và TimeoutError.

Connection gửi dữ liệu không hợp lệ sẽ bị đóng nếu cần thiết.

Không làm dừng toàn bộ Admin Server khi một connection gặp lỗi.

Không ghi toàn bộ malformed payload vào log.

Không sử dụng pickle, eval hoặc thực thi dữ liệu nhận được từ network.

### Graceful Shutdown

Admin và Agent hỗ trợ:

- SIGINT.
- SIGTERM.
- Ctrl+C.

Signal handler chỉ đặt shutdown flag, không thực hiện blocking operation hoặc lock phức tạp.

Agent:

- Dừng Collector.
- Dừng reconnect loop.
- Dừng heartbeat.
- Gửi disconnect theo best-effort.
- Đóng pending và active sockets.
- Join network workers.

Admin:

- Dừng accept loop.
- Đóng listening socket.
- Đóng active session sockets.
- Join connection workers.
- Giải phóng trạng thái connection.

Không sử dụng daemon threads để che giấu resource leaks.

---

## 17. Môi trường triển khai

Kiến trúc triển khai được thống nhất từ Phase 01:

| Machine | Operating System | Role |
|---|---|---|
| Máy thật | Linux | Admin Monitor |
| VM 01 | Ubuntu Server | Monitoring Agent — server-01 |
| VM 02 | Ubuntu Server | Monitoring Agent — server-02 |

Cấu hình network:

- NAT mặc định.
- DHCP mặc định.
- Không sử dụng IP tĩnh.
- Không sử dụng Bridged Adapter.
- Không sử dụng Host-only Adapter.
- Không sử dụng Port Forwarding.
- Không yêu cầu Agent giao tiếp trực tiếp với nhau.

Hai máy ảo có thể cùng mang địa chỉ IP 10.0.2.15 nếu sử dụng các mạng NAT riêng biệt.

Agent ID là định danh duy nhất của từng máy.

Admin lắng nghe tại 0.0.0.0:9000.

Agent sử dụng địa chỉ IPv4 thực tế có thể truy cập của máy Admin, không sử dụng 0.0.0.0 làm địa chỉ đích.

Kết nối TCP từ máy ảo đến máy thật đã được kiểm chứng thành công mà không cần thay đổi NAT hoặc DHCP.

---

## 18. Hướng dẫn chạy hệ thống

### Cài đặt uv trên Ubuntu Server

Nếu máy chưa có uv:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh

export PATH="$HOME/.local/bin:$PATH"

uv python install 3.12
```

### Cài đặt dependencies

Thực hiện trên Admin và các Agent:

```bash
cd ~/NetworkMonitor

uv sync --locked
```

### Khởi động Admin

Trên máy thật:

```bash
uv run python -m network_monitor.admin \
    --config config/admin.toml \
    --hosts config/hosts.toml
```

### Kiểm tra listening socket

```bash
ss -ltnp 'sport = :9000'
```

### Xác định địa chỉ IPv4 của Admin

```bash
ip -4 addr

ip route
```

### Kiểm tra TCP connectivity từ máy ảo

```bash
nc -vz <ADMIN_IP> 9000
```

Thay `<ADMIN_IP>` bằng địa chỉ IPv4 thực tế trước khi thực hiện lệnh.

Lệnh nc chỉ kiểm tra kết nối TCP, không thực hiện Agent Registration. Admin có thể ghi nhận connection đóng với Agent ID bằng None. Đây không phải lỗi Collector hoặc registration của Agent thật.

### Khởi động Agent Network Mode

Trên mỗi máy ảo:

```bash
uv run python -m network_monitor.agent \
    --config config/agent.toml \
    --connect
```

### Standalone Mode

Các lệnh Phase 02 tiếp tục hoạt động:

```bash
uv run python -m network_monitor.agent \
    --config config/agent.toml
```

```bash
uv run python -m network_monitor.agent \
    --config config/agent.toml \
    --once
```

```bash
uv run python -m network_monitor.agent \
    --config config/agent.toml \
    --once --json
```

```bash
uv run python -m network_monitor.agent \
    --config config/agent.toml \
    --json
```

Flag `--connect` không được kết hợp với `--once` hoặc `--json`.

### Logging

Admin:

```bash
tail -f logs/admin.log
```

Agent:

```bash
tail -f logs/agent.log
```

INFO logging hiển thị:

- Server startup.
- Agent connected.
- Agent registered.
- Agent disconnected.
- Reconnect.
- Shutdown.

Để kiểm tra snapshot và heartbeat, sửa `config/admin.toml`:

```toml
[logging]
level = "DEBUG"
file = "logs/admin.log"
```

Sau đó khởi động lại Admin.

DEBUG logging cho phép theo dõi message reception, Agent ID, snapshot timestamp và heartbeat mà không cần hiển thị toàn bộ thông số CPU, RAM, Disk hoặc Process List.

Nhấn Ctrl+C để dừng chương trình an toàn.

---

## 19. Testing & Validation

Codex đã thực hiện kiểm thử, phát hiện lỗi, sửa mã nguồn và chạy lại toàn bộ test suite trên máy Linux phát triển.

### Kết quả kiểm thử

| Test Category | Total | Passed | Failed |
|---|---:|---:|---:|
| Phase 01–02 Regression Tests | 124 | 124 | 0 |
| Phase 03 New Tests | 96 | 96 | 0 |
| Tổng | 220 | 220 | 0 |

Không có test bị skip.

### Code Coverage

| Module | Coverage |
|---|---:|
| Overall | 99,57% |
| Protocol | 99,21% |
| TCP Server | 100% |
| TCP Client | 98,51% |

Statements covered: 1163/1168.

### Code Quality

| Hạng mục | Kết quả |
|---|---|
| Ruff check | Passed |
| Ruff format check | Passed |
| Git diff check | Passed |
| uv sync --locked | Passed |
| Files format checked | 45 |
| Repeated Integration Testing | 5/5 Passed |
| Integration Tests mỗi lượt | 42 |
| Tổng lượt integration tests chạy lặp | 210 |

### Các trường hợp đã kiểm thử

Protocol:

- Encoding và decoding.
- JSON UTF-8.
- Partial header và partial payload.
- Multiple frames.
- Invalid message.
- Invalid schema.
- Oversized payload.
- Invalid UTF-8.
- Malformed JSON.
- NaN, Infinity và numeric overflow.
- Unexpected EOF.
- Frame timeout.

TCP Client:

- Connection establishment.
- Connection refused.
- Registration success và failure.
- Heartbeat acknowledgement.
- Heartbeat timeout.
- Automatic reconnection.
- Admin restart recovery.
- Offline collection.
- Bounded snapshot buffer.
- Shutdown trong lúc connecting hoặc registering.

TCP Server:

- Server startup.
- Agent registration.
- Duplicate Agent ID.
- Unknown Agent ID.
- Invalid metrics.
- Connection limit.
- Registration timeout.
- Heartbeat timeout.
- Callback failure.
- Malformed client isolation.
- Multiple simultaneous connections.

Integration:

- Real TCP loopback connections.
- Hai Collector gửi metrics đồng thời.
- Dừng một Agent không ảnh hưởng Agent còn lại.
- Agent hoạt động khi Admin offline.
- Admin restart và connection recovery.
- SIGINT/SIGTERM bằng subprocess thật.
- Graceful shutdown khi đang có partial frame hoặc pending connection.

### Lệnh kiểm thử

```bash
uv run pytest
```

```bash
uv run pytest --cov=network_monitor \
    --cov-report=term-missing
```

```bash
uv run pytest tests/integration
```

```bash
uv run pytest \
    tests/test_protocol.py \
    tests/test_network_config_cli.py
```

```bash
uv run ruff check .

uv run ruff format --check .

git diff --check
```

---

## 20. Các lỗi đã phát hiện và khắc phục

| ID | Vấn đề | Giải pháp |
|---|---|---|
| 01 | Timeout giữa frame có thể làm mất đồng bộ TCP stream | Sử dụng absolute deadline cho toàn bộ frame và đóng connection lỗi |
| 02 | Cleanup connection cũ có thể xóa session mới cùng Agent ID | Kiểm tra socket ownership dưới lock |
| 03 | Shutdown có thể bị chậm khi chờ partial registration ACK | Đóng pending socket để giải phóng thao tác chờ |
| 04 | JSON exponent overflow có thể tạo Infinity | Kiểm tra numeric value hữu hạn trong JSON decoder |
| 05 | Metrics payload có thể chứa sai kiểu dữ liệu ở các trường lồng nhau | Validate đệ quy dựa trên dataclass schema |
| 06 | DNS resolution có thể blocking ngoài socket timeout | Giới hạn endpoint là IPv4 dạng số và sử dụng nonblocking connect có deadline |
| 07 | Sandbox hạn chế socket và uv cache trong quá trình testing | Thực hiện validation với quyền phù hợp, không skip tests |

Các lỗi kỹ thuật đã được sửa và bổ sung regression tests tương ứng.

Không thay đổi công thức Collector hoặc snapshot schema để khắc phục các lỗi network.

---

## 21. Runtime & Performance

Runtime validation script:

```text
scripts/validate_phase03.py
```

Thực hiện:

```bash
uv run python scripts/validate_phase03.py \
    --seconds 300
```

Benchmark sử dụng:

- SystemMetricsCollector thật.
- Một Monitoring Agent.
- Một Admin TCP Server.
- Real TCP loopback connection.
- Collection interval 1 giây.
- Runtime khoảng 5 phút.
- Admin được dừng trong 2 giây và khởi động lại trong quá trình kiểm thử.

### Kết quả benchmark

| Chỉ số | Kết quả |
|---|---:|
| Runtime | 300,020997 giây |
| Connection time cuối | 0,086 ms |
| Registration time cuối | 0,751 ms |
| Snapshots collected | 299 |
| Snapshots sent | 295 |
| Snapshots received | 295 |
| Snapshots dropped | 4 |
| Average received interval | 1,013609 giây |
| Average JSON payload size | 84.393,59 bytes |
| Application throughput | 83.029,12 bytes/s |
| Heartbeats sent | 99 |
| Heartbeats received | 99 |
| Heartbeat acknowledgements | 99 |
| Connection attempts | 2 |
| Reconnection attempts | 1 |
| Recovery time | 3,083851 giây |
| Protocol errors | 0 |
| Collection error entries | 1 |
| Combined CPU usage | 20,29% của một logical CPU |
| Combined RAM minimum | 21,96 MiB |
| Combined RAM maximum | 25,59 MiB |
| Minimum threads | 4 |
| Maximum threads | 6 |
| Shutdown duration | 79,65 ms |

Kết quả:

- Toàn bộ 295 snapshot được gửi đều được Admin nhận trong bài benchmark.
- Bốn snapshot bị thay thế trong thời gian Admin gián đoạn.
- Không phát sinh protocol error.
- Toàn bộ 99 heartbeat được nhận và phản hồi.
- Agent tự động reconnect thành công.
- Graceful shutdown hoàn thành trong khoảng 80 ms.
- Thread count trở về trạng thái phù hợp sau cleanup.

Một collection error entry thuộc trường hợp `process.exited`, xảy ra khi process kết thúc trong quá trình sampling, không phải lỗi TCP.

CPU, RAM và thread count là số liệu tổng hợp của benchmark harness, Collector và cả hai đầu transport.

Không sử dụng các số liệu này để kết luận network overhead riêng biệt.

Không so sánh trực tiếp với benchmark Phase 02 vì điều kiện đo và workload khác nhau.

Benchmark chỉ in JSON ra stdout, không tạo tài liệu runtime JSON riêng trong `docs/`.

---

## 22. Virtual Machine Verification

Sau khi Codex hoàn thành implementation và local testing, người phát triển đã thực hiện kiểm thử trên môi trường triển khai thực tế.

Admin được chạy trên máy thật Linux.

Monitoring Agent được chạy trên máy ảo Ubuntu Server.

Giữ nguyên cấu hình NAT và DHCP đã thiết lập từ Phase 01.

### TCP Connection và Registration

Admin được khởi động bằng:

```bash
uv run python -m network_monitor.admin \
    --config config/admin.toml \
    --hosts config/hosts.toml
```

Log thực tế ghi nhận:

```text
2026-12-06 18:25:46,818 INFO network_monitor.admin.server:
Server listening on 0.0.0.0:9000

2026-12-06 18:28:47,887 INFO network_monitor.admin.server:
Agent connected: ('192.168.41.105', 39966)

2026-12-06 18:28:47,888 INFO network_monitor.admin.server:
Agent disconnected: None

2026-12-06 18:29:35,369 INFO network_monitor.admin.server:
Agent connected: ('192.168.41.105', 34580)

2026-12-06 18:29:35,371 INFO network_monitor.admin.server:
Agent registered: server-01
```

Kết quả xác nhận:

- Admin TCP Server đã khởi động thành công.
- Port 9000 có thể được truy cập từ máy ảo.
- Agent thiết lập TCP connection thành công.
- Agent ID server-01 được đăng ký thành công.

Connection đóng với ID bằng None là connection chưa hoàn tất registration, phù hợp với trường hợp kiểm tra TCP bằng nc.

Địa chỉ và source port trong log không được sử dụng làm định danh Agent.

### Metrics Transmission Verification

Ban đầu Admin sử dụng logging level INFO nên chỉ hiển thị các sự kiện startup, connection và registration.

Sau khi chuyển logging level thành DEBUG, người phát triển đã xác nhận Admin nhận được snapshot từ Agent.

Điều này xác nhận tầng truyền dữ liệu giữa máy ảo và máy thật hoạt động thành công.

Không cần hiển thị trực tiếp thông số CPU, RAM, Disk, Network hoặc Process List trong Phase 03.

Việc hiển thị thông số tổng quan và chi tiết thuộc phạm vi Phase 05 và Phase 06.

### Automatic Reconnection Verification

Người phát triển đã thực hiện khởi động lại Admin trong khi Agent đang hoạt động.

Kết quả thực tế:

- Agent phát hiện sự gián đoạn kết nối.
- Agent không cần được khởi động lại thủ công.
- Agent tự động kết nối lại thành công khi Admin hoạt động trở lại.

Cơ chế automatic reconnection đã được xác nhận trên môi trường máy thật và máy ảo, ngoài kết quả integration tests cục bộ trước đó.

### Tổng hợp kết quả kiểm thử thực tế

| Hạng mục | Kết quả |
|---|---|
| Admin TCP Server startup | Passed |
| TCP connectivity từ VM | Passed |
| Agent registration | Passed |
| Agent ID validation | Passed đối với server-01 |
| DEBUG logging | Passed |
| Snapshot transmission | Passed |
| Admin snapshot reception | Passed |
| Admin restart | Passed |
| Automatic reconnection | Passed |
| NAT/DHCP compatibility | Passed |
| Hai Agent đồng thời trên hai VM | Chưa ghi nhận riêng |
| Connection isolation trên hai VM | Chưa ghi nhận riêng |

Hai trường hợp multiple simultaneous connections và connection isolation đã vượt qua integration tests sử dụng TCP thật trên máy phát triển.

Chưa có benchmark riêng trên từng VM hoặc số liệu định lượng recovery time thực tế qua NAT.

Các kết quả đã xác nhận đủ để tiếp tục triển khai Phase 04.

---

## 23. Known Limitations

- Chưa triển khai TLS.
- Chưa có authentication hoặc cryptographic authorization.
- Agent allowlist không có khả năng chống giả mạo Agent ID.
- Không triển khai trực tiếp trên Internet.
- Chỉ hỗ trợ địa chỉ IPv4 dạng số ở TCP Client.
- Chưa hỗ trợ hostname, DNS hoặc IPv6.
- Không có compression hoặc delta encoding.
- Không có ACK riêng cho từng metrics message.
- Không đảm bảo exactly-once delivery.
- Không lưu lịch sử metrics khi mất kết nối.
- Không có disk buffering.
- Không hỗ trợ remote commands.
- Full snapshot có thể chứa thông tin process, username, command và network; chỉ sử dụng trong mạng tin cậy.
- Thread-per-connection có giới hạn mặc định 32.
- Chưa benchmark khả năng hoạt động với 32 Agent đồng thời.
- Callback xử lý metrics phải hoàn thành nhanh.
- Frame lớn trên đường truyền chậm có thể gây I/O timeout.
- Benchmark 5 phút chưa thay thế soak test nhiều giờ hoặc nhiều ngày.
- Chưa có benchmark riêng trên từng VM thực tế.
- Chưa ghi nhận riêng kết quả kiểm thử đồng thời hai Agent trên hai VM.
- Chưa triển khai Agent Registry nghiệp vụ.
- Chưa triển khai Metrics Store.
- Chưa triển khai Historical Metrics Buffer.
- Chưa triển khai Textual TUI.

Các giới hạn trên không ngăn cản việc tiếp tục triển khai Phase 04.

---

## 24. Kết quả Phase 03

- [x] Hoàn thành TCP Client.
- [x] Hoàn thành TCP Server.
- [x] Hoàn thành Message Protocol version 1.
- [x] Hoàn thành JSON Encoding và Decoding.
- [x] Hoàn thành Length-Prefixed Framing.
- [x] Hoàn thành Partial Read và Partial Write Handling.
- [x] Hoàn thành Message Size Validation.
- [x] Hoàn thành Protocol và Schema Validation.
- [x] Hoàn thành Agent Registration.
- [x] Hoàn thành Registration Acknowledgement.
- [x] Hoàn thành Agent Allowlist.
- [x] Hoàn thành Duplicate Agent ID Detection.
- [x] Hoàn thành Full System Metrics Transmission.
- [x] Hoàn thành Collector Integration.
- [x] Hoàn thành Latest Snapshot Buffer.
- [x] Hoàn thành Offline Collection.
- [x] Hoàn thành Heartbeat.
- [x] Hoàn thành Heartbeat Acknowledgement.
- [x] Hoàn thành Heartbeat Timeout Detection.
- [x] Hoàn thành Automatic Reconnection.
- [x] Hoàn thành Connection Lifecycle Management.
- [x] Hoàn thành Multiple TCP Connections ở tầng transport.
- [x] Hoàn thành Protocol Error Isolation.
- [x] Hoàn thành Admin CLI.
- [x] Hoàn thành Agent Network Mode.
- [x] Bảo toàn Agent Standalone Mode.
- [x] Hoàn thành Graceful Shutdown.
- [x] Hoàn thành 220 Unit và Integration Tests.
- [x] Đạt Code Coverage 99,57%.
- [x] Hoàn thành Ruff check và format check.
- [x] Hoàn thành Repeated Integration Testing.
- [x] Hoàn thành Runtime Benchmark 5 phút.
- [x] Xác nhận TCP connectivity trên máy ảo thực tế.
- [x] Xác nhận Agent Registration trên máy ảo thực tế.
- [x] Xác nhận Admin nhận snapshot từ máy ảo.
- [x] Xác nhận DEBUG logging.
- [x] Xác nhận Automatic Reconnection khi Admin khởi động lại.
- [x] Giữ nguyên NAT và DHCP.
- [x] Giữ nguyên System Metrics Collector.
- [x] Giữ nguyên SystemMetricsSnapshot schema version 1.
- [x] Không bổ sung dependency mới.
- [x] Không thay đổi uv.lock.
- [x] Hoàn thành README và tài liệu Phase 03.
- [ ] Kiểm chứng riêng Agent 02 trên VM thực tế.
- [ ] Kiểm chứng đồng thời hai Agent trên hai VM thực tế.
- [ ] Kiểm chứng connection isolation trên hai VM thực tế.
- [ ] Git commit Phase 03 nếu chưa thực hiện.

Trạng thái:

**Phase 03 — Implementation & Local Testing Completed, VM Connectivity, Metrics Transmission & Reconnection Verified.**

Đủ điều kiện chuyển sang Phase 04.

---

## 25. Lộ trình phát triển

| Phase | Nội dung | Trạng thái |
|---|---|---|
| 01 | Project Initialization | Completed |
| 02 | System Metrics Collector | Runtime Verified |
| 03 | TCP Socket & Protocol | Implemented & VM Connectivity Verified |
| 04 | Multi-Agent System | Next |
| 05 | TUI — Server Overview | Pending |
| 06 | TUI — Server Detail | Pending |
| 07 | Deployment & Testing | Pending |
| 08 | Documentation & Report | Pending |

Ba trong tám giai đoạn đã hoàn thành phần triển khai.

Tiến độ theo số lượng giai đoạn: 37,5%.

---

## 26. Giai đoạn tiếp theo — Multi-Agent System

Phase 04 tập trung xây dựng tầng quản lý nhiều Agent trên Admin Monitor.

Phase 03 đã hoàn thành tầng TCP transport nhưng chưa xây dựng hệ thống quản lý Agent ở mức nghiệp vụ.

Kiến trúc mục tiêu Phase 04:

```text
Monitoring Agents
        |
        | TCP / JSON
        v
Admin TCP Server
        |
        v
Protocol Validation
        |
        v
Multi-Agent Manager
        |
        ├── Agent Registry
        ├── Session Manager
        ├── Status Manager
        ├── Metrics Store
        └── Historical Metrics Buffer
                    |
                    v
              Data Provider
                    |
                    v
              Textual TUI
              (Phase 05/06)
```

### Các thành phần cần triển khai

| Thành phần | Chức năng |
|---|---|
| Agent Registry | Quản lý danh sách các máy đã đăng ký |
| Session Manager | Quản lý phiên kết nối của từng Agent |
| Status Manager | Theo dõi trạng thái Online/Offline |
| Metrics Store | Lưu snapshot mới nhất của từng Agent |
| Historical Metrics Buffer | Lưu lịch sử thông số có giới hạn |
| Thread-safe State Management | Đồng bộ dữ liệu giữa các connection threads |
| Data Provider | Cung cấp dữ liệu thống nhất cho TUI |
| Lifecycle Callbacks | Thông báo registration, disconnect, timeout và reconnect |

### Các yêu cầu

- Tái sử dụng toàn bộ TCP transport từ Phase 03.
- Không viết lại TCP Client hoặc TCP Server nếu không cần thiết.
- Giữ nguyên Message Protocol version 1.
- Giữ nguyên SystemMetricsSnapshot schema version 1.
- Sử dụng Agent ID làm định danh duy nhất.
- Sử dụng `config/hosts.toml` làm danh sách máy được giám sát.
- Quản lý Agent Online và Offline.
- Lưu snapshot mới nhất của từng Agent trong bộ nhớ.
- Giữ lại snapshot gần nhất khi Agent mất kết nối và đánh dấu dữ liệu cũ.
- Xây dựng historical metrics buffer có giới hạn để phục vụ biểu đồ.
- Quản lý timestamp nhận dữ liệu tại Admin.
- Phân biệt timestamp từ Agent và thời điểm Admin nhận snapshot.
- Xây dựng lifecycle callback hoặc status API phù hợp.
- Tái sử dụng `on_metrics(envelope)` làm điểm tiếp nhận dữ liệu đã validate.
- Không truy cập trực tiếp dictionary sessions nội bộ của TCP Server từ tầng nghiệp vụ.
- Đảm bảo thread safety.
- Không tạo unbounded history hoặc unbounded queue.
- Không sử dụng database.
- Không triển khai HTTP API hoặc WebSocket.
- Không triển khai Textual TUI trong Phase 04.
- Giữ nguyên môi trường NAT và DHCP.
- Bổ sung unit tests, integration tests và runtime validation.
- Tổng hợp toàn bộ kết quả vào `docs/phase-04.md`.

**Mục tiêu đầu ra:** Xây dựng phần lõi Multi-Agent System có khả năng quản lý nhiều máy Linux đồng thời, theo dõi trạng thái kết nối, lưu trữ snapshot mới nhất và lịch sử metrics có giới hạn, đồng thời cung cấp interface thống nhất cho giao diện Textual TUI trong Phase 05 và Phase 06.
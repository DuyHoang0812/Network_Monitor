# Network Monitor — Phase 03: TCP Socket & Protocol

## 1. Tổng quan

Đã triển khai TCP transport giữa Agent và Admin, giữ nguyên Collector Phase 02.
Local verification được ghi nhận bên dưới. **VM verification: pending**; chưa có quyền
truy cập hai VM để xác nhận giao tiếp thực tế. Không commit hoặc push.

## 2. Mục tiêu và phạm vi

Agent chủ động kết nối, đăng ký ID, gửi toàn bộ snapshot schema 1, heartbeat riêng,
tự reconnect khi Admin khởi động lại. Admin hỗ trợ nhiều connection đồng thời với
giới hạn tài nguyên. Không có Registry nghiệp vụ, Metrics Store, lịch sử hoặc TUI.

## 3. Technology Stack

Python 3.12.16, uv, psutil, dataclasses, TOML/tomllib, argparse, logging, threading,
socket, struct, select, JSON, pytest/pytest-cov và Ruff. Không thêm dependency;
`uv.lock` không thay đổi. Textual đã tồn tại trong dependency từ trước, không được
sử dụng trong Phase 03.

## 4. Cấu trúc và file

| File | Vai trò |
|---|---|
| `common/protocol/__init__.py` | Envelope, schema validation, codec, framing, socket cleanup |
| `common/config.py` | Giữ AgentConfig; thêm ConnectionConfig, loaders Admin/connection/hosts |
| `agent/client.py` | TCP client, latest buffer, reconnect, heartbeat, lifecycle |
| `agent/__main__.py` | Thêm `--connect`, SIGTERM và network cleanup |
| `admin/server.py` | Bounded thread-per-connection server, allowlist, callback |
| `admin/__main__.py` | Admin CLI và shutdown |
| `config/agent.toml`, `config/admin.toml` | Default timeout và placeholder địa chỉ Admin |
| `tests/test_protocol.py` | Codec, framing, invalid inputs, EOF và deadlines |
| `tests/test_network_config_cli.py` | Config validation, CLI, signal wiring |
| `tests/integration/test_tcp_runtime.py` | TCP thật, recovery, hai collector, isolation, failure injection |
| `tests/integration/test_tcp_signals.py` | SIGINT/SIGTERM với subprocess thật |
| `scripts/validate_phase03.py` | Benchmark real collector qua loopback, Admin restart |
| `README.md`, `docs/phase-03.md` | Usage và bàn giao |

Collector, models, tests Phase 02 và script validate_phase02 giữ nguyên. Tài liệu
Phase 02 chỉ sửa tham chiếu đến hai file đã xóa; giữ nguyên kết quả lịch sử. Các
thay đổi/tệp xóa của người phát triển có trước nhiệm vụ được bảo toàn.

## 5. Kiến trúc TCP

```text
Collector (main thread CLI)
  -> submit(snapshot), lock ngắn, latest slot
  -> client worker: connect/register, heartbeat + metrics sender
  <- ACK receiver worker, chỉ tồn tại trong connection được chấp nhận
  -> TCP -> Admin accept thread
              -> tối đa max_connections session threads
              -> validation -> on_metrics(envelope)
```

Mỗi socket chỉ có một writer, nên các frame không xen kẽ. Collector không biết
socket, tiếp tục sampling và giữ baseline khi offline. Heartbeat được kiểm tra
mỗi vòng network worker, kể cả không có snapshot; sendall có timeout hữu hạn.
Socket lỗi/timeout trong frame luôn đóng, không cố đọc lại stream mất đồng bộ.

## 6. Message Protocol

```json
{"protocol_version":1,"type":"heartbeat","agent_id":"server-01","timestamp":"2026-12-06T10:00:00Z","payload":{}}
```

UTC ISO 8601 (`Z` hoặc `+00:00`). `protocol_version=1` độc lập với
`payload.schema_version=1` của register/metrics. Agent ID là định danh, không dùng
IP hay MAC. Không có message thực thi command.

## 7. Framing

4 byte unsigned big-endian (`!I`) chứa số byte UTF-8 JSON, tiếp theo đúng N bytes.
Default tối đa 16 MiB. Kiểm tra header trước khi đọc body. `recv_exact` đọc chunk
không quá 64 KiB, giữ bytes đã nhận cho đến đủ; deadline tuyệt đối áp dụng cả
header/body nên trickle traffic không kéo dài connection vô hạn. `sendall` xử lý
partial writes. Timeout/EOF giữa frame kết thúc connection.

## 8. Message types và validation

| Type | Hướng | Payload |
|---|---|---|
| register | Agent → Admin | agent_name, hostname, schema_version |
| register_ack | Admin → Agent | accepted: boolean |
| metrics | Agent → Admin | Toàn bộ SystemMetricsSnapshot.to_dict() |
| heartbeat | Agent → Admin | {} |
| heartbeat_ack | Admin → Agent | {} |
| disconnect | Agent → Admin | {} |
| error | Admin → Agent | code, message |

Reject type lạ, thiếu field, sai type (bao gồm bool thay int), version khác 1,
ID rỗng, timestamp không UTC, JSON không phải object, malformed JSON, invalid UTF-8,
NaN/Infinity và số mũ overflow. Schema metrics kiểm tra đệ quy theo annotations
của dataclasses hiện có; giữ các trường nullable. Không thay đổi công thức metrics.

## 9. Registration

Admin tải các ID enabled từ `config/hosts.toml`. Connection phải register trước;
Agent chờ accepted ACK đúng ID mới gửi metrics. Lock bảo vệ check-and-insert
sessions; duplicate ID mới bị từ chối. Cleanup chỉ xóa entry nếu socket vẫn là
chủ sở hữu entry đó. ID unknown nhận accepted=false. Protocol/schema sai nhận
error khi gửi phản hồi còn khả thi. Sau disconnect/timeout, ID có thể đăng ký lại.

## 10. Metrics transmission

Payload chứa system, CPU, RAM/swap, disk, network, full process list, top CPU/RAM,
collection_errors. Không summary-only, delta, compression hoặc backlog replay.
Envelope ID, snapshot ID và registered ID phải khớp. Callback `on_metrics` nhận
envelope đã validate, chạy trên session thread; người dùng callback phải trả về
nhanh, không blocking vô hạn. Callback exception chỉ kết thúc session liên quan.

## 11. Heartbeat và timeout

Mặc định heartbeat 3s, heartbeat timeout 10s, connect timeout 5s, registration
5s, socket send timeout 1s. Admin deadline chỉ được gia hạn bởi heartbeat hợp lệ;
metrics không gia hạn deadline. Client theo dõi ACK bằng monotonic riêng, không
dùng clock của máy từ xa. Partial frame không vô hiệu hóa deadline. Một send quá
chậm hết io_timeout sẽ làm connection đóng và reconnect.

## 12. Automatic reconnection

Mỗi attempt tạo socket mới, register lại. Chờ Event 5s giữa các attempts để có
thể dừng ngay trong reconnect delay. Refused, reset, broken pipe, EOF, timeout và
ACK lỗi dẫn đến cleanup/retry. Latest snapshot thay thế snapshot cũ trong khi
mất kết nối; không reset Collector.

## 13. Lifecycle

DISCONNECTED → CONNECTING → REGISTERING → CONNECTED → DISCONNECTED.
Khi stop: STOPPING → cleanup → STOPPED. `TCPClient` dùng một vòng đời start/stop;
tạo instance mới nếu cần chạy lại client. `TCPServer.start(port=0)` hỗ trợ ephemeral
port cho test, trong khi cấu hình vận hành yêu cầu port 1–65535.

## 14. Collector integration

CLI chạy collector.run(client.submit, stop_event). Callback submit chỉ thay một
reference dưới lock. Tối đa một pending snapshot và một snapshot đang encode/send;
không tạo thread mỗi snapshot. Counters collected/sent/dropped hỗ trợ validation;
chúng là diagnostics của transport, không phải Metrics Store.

## 15. Configuration

Giữ các section hiện có. Agent thêm heartbeat_timeout=10; Admin `[monitor]` thêm
registration_timeout=5, io_timeout=1, max_message_size=16777216. Các key network
khác có defaults trong ConnectionConfig. Admin `[server]` giữ max_connections=32,
backlog=32. `[monitor].history_size`, `[tui]` được giữ nhưng chưa dùng.

Agent network mode tải `[server]` và `[connection]`; standalone không phụ thuộc
network config. Port/size/connection counts là số nguyên dương; interval/timeout
hữu hạn dương; heartbeat timeout Agent lớn hơn interval. Host và ID không rỗng.
Network client hiện hỗ trợ **địa chỉ IPv4 dạng số**; không dùng hostname/DNS nhằm
tránh DNS resolution blocking không thể hủy bằng timeout socket. Điền IPv4 Admin
thay `<ADMIN_IP>` trước khi chạy. Không hardcode IP máy thật trong repository.

## 16. CLI usage

```bash
uv sync --locked
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml
uv run python -m network_monitor.agent --config config/agent.toml --connect
uv run python -m network_monitor.agent --config config/agent.toml
uv run python -m network_monitor.agent --config config/agent.toml --once
uv run python -m network_monitor.agent --config config/agent.toml --once --json
uv run python -m network_monitor.agent --config config/agent.toml --json
```

`--connect` kết hợp `--once` hoặc `--json` bị argparse reject (exit 2). Không kết nối
mạng trong standalone. INFO ghi listen/connect/register/disconnect/retry/shutdown;
DEBUG ghi snapshot ID/timestamp và heartbeat. Không in process list mỗi giây.

## 17. Error handling

ProtocolError có code (`invalid_message`, `unsupported_protocol`,
`unsupported_schema`, `invalid_json`, `invalid_frame`, `message_too_large`,
`registration_required`, `unexpected_message`). EOFError/OSError/TimeoutError
phân biệt lỗi transport. Không log raw malformed payload. Không pickle/eval.
Error response best-effort và connection đóng; connection khác tiếp tục hoạt động.

## 18. Graceful shutdown

SIGINT/SIGTERM handler chỉ gán boolean, không lock/join/send. Luồng chính dừng
Collector rồi client; sender gửi disconnect best-effort, đóng socket để đánh thức
receiver, join có giới hạn. Stop khi registering/connecting đóng pending socket.
Admin ngừng accept, đóng listener và toàn bộ session sockets, join workers.
Không daemon threads để che giấu leak. Callback của Phase 04 phải tuân thủ hợp
đồng nonblocking; Python không thể cưỡng chế kết thúc callback người dùng bị treo.

## 19. Testing results

Baseline trước chỉnh sửa: **124 passed**, Python 3.12.16. Không xóa regression test.
Kết quả cuối: **220 passed, 0 failed, 0 skipped** (124 regression + 96 tests mới).
Coverage statements: **99,57% (1163/1168)**; protocol 99,21%, server 100%, client
98,51%. Ruff check và format check pass (45 files); git diff --check pass.
`uv sync --locked` thành công, lockfile không thay đổi.

Integration suite gồm 42 tests; **5/5 lần lặp pass (210 lượt test)**, mỗi lần khoảng
14–16 giây. Không có test skipped hoặc thread warning trong các lần chạy này.

```bash
uv run pytest
uv run pytest --cov=network_monitor --cov-report=term-missing
uv run pytest tests/test_protocol.py tests/test_network_config_cli.py
uv run pytest tests/integration
uv run ruff check .
uv run ruff format --check .
git diff --check
```

Các scenario thật: offline collection/recovery, restart, hai collector cùng gửi,
dừng một client, malformed client isolation, heartbeat timeout, registration timeout,
partial reads, duplicate cleanup, bounded buffer, callback failure, connection limit.
Broken pipe/reset khi send được failure-inject; integration vẫn dùng real sockets.
SIGINT/SIGTERM được gửi tới subprocess thật, gồm chờ registration/partial ACK,
offline reconnect delay, connected và Admin có nhiều pending connections.

## 20. Runtime and performance

```bash
uv run python scripts/validate_phase03.py --seconds 300
```

Script in JSON ra stdout, không tạo benchmark JSON trong docs. Dùng collector thật,
TCP loopback, interval 1s, một Agent và Admin trong cùng process (thread riêng).
Giữa bài chạy dừng Admin 2s rồi khởi động lại cùng port. RSS/CPU/thread là tổng của
harness + collector + hai đầu transport, **không phải overhead riêng network**.
Throughput là bytes application gửi gồm frame/control, không gồm TCP/IP overhead.
Interval trung bình có bao gồm khoảng gián đoạn restart. Connect/registration time
là connection thành công cuối. Collection errors tính số entries, có thể có lỗi
process biến mất hoặc quyền truy cập do psutil ghi nhận.

Không so sánh trực tiếp với Phase 02: workload, process count, harness/threading và
điều kiện chạy khác. Kết quả Phase 02 là lịch sử, không dùng thay cho số đo Phase 03.

### Kết quả đo thực tế (bản mã cuối)

| Metric | Giá trị |
|---|---:|
| duration_seconds | 300.020997 |
| connection_seconds_last | 0.000086 |
| registration_seconds_last | 0.000751 |
| collected | 299 |
| sent | 295 |
| received | 295 |
| dropped | 4 |
| average_received_interval_seconds_including_restart | 1.013609 |
| average_json_payload_bytes | 84393.586441 |
| outbound_application_bytes_per_second | 83029.118697 |
| heartbeats_sent | 99 |
| heartbeats_received | 99 |
| heartbeat_acknowledgements | 99 |
| connection_attempts | 2 |
| reconnection_attempts | 1 |
| recovery_seconds | 3.083851 |
| protocol_errors | 0 |
| collection_errors | 1 |
| combined_cpu_percent_one_core | 20.293192 |
| combined_rss_mib_min | 21.960938 |
| combined_rss_mib_max | 25.593750 |
| threads_min | 4 |
| threads_max | 6 |
| shutdown_seconds | 0.079649 |

Một entry collection_errors là `process.exited` (2 process kết thúc trong lúc
sampling), không phải lỗi TCP. 4 snapshot bị bỏ do latest buffer thay thế trong
khoảng Admin restart. 295 sent = 295 received trong bài đo này. Thread count
trở về sau cleanup được kiểm tra bằng assertions của harness. Bài đo chạy trên
máy phát triển có workload kiểm thử khác, không phải benchmark môi trường cô lập.

## 21. Lỗi phát hiện và khắc phục

- Sandbox chặn socket/cache uv: chạy validation được cấp quyền ngoài sandbox;
  không skip tests để che lỗi môi trường.
- Timeout giữa frame có nguy cơ lệch framing: dùng deadline toàn frame và đóng
  connection khi timeout; tests partial header/body + EOF.
- Duplicate cleanup có thể xóa session mới: đối chiếu socket ownership dưới lock;
  test reject duplicate, đóng cũ rồi register lại.
- Registration chờ frame dở có thể chậm shutdown: stop đóng pending socket;
  test partial ACK với registration_timeout=30s vẫn dừng dưới 1s.
- Numeric JSON overflow (`1e999`) vẫn được decoder Python chuyển thành infinity:
  parse_float kiểm tra hữu hạn, ngoài parse_constant; regression codec.
- Payload metrics cần kiểm tra cả type sâu trong dataclass: validation theo schema
  hiện có, không sửa model hoặc bỏ full process list.
- DNS hệ thống có thể bỏ qua connect timeout: giới hạn endpoint client là IPv4 số,
  nonblocking connect và poll có deadline. Không hứa hỗ trợ hostname/IPv6.

## 22. Known limitations

Không TLS, authentication, authorization mật mã, compression, disk buffering,
remote commands hay history. Allowlist ID **không phải authentication**; client bất
kỳ biết ID có thể giả mạo. Không triển khai trực tiếp trên Internet. Full snapshots
có command/process/user/network information: chỉ dùng mạng tin cậy.

Thread-per-connection có giới hạn mặc định 32; max payload nhân với số connection
là chi phí bộ nhớ đáng lưu ý. Max message size configurable, không nên tăng tùy ý.
Một sender tuần tự ưu tiên heartbeat trước snapshot; send bị timeout sẽ reconnect,
không bảo đảm vận chuyển frame 16MiB qua đường truyền quá chậm trong io_timeout=1s.
Không có ACK cho metrics; sent nghĩa sendall thành công, không đảm bảo Admin callback
đã xử lý. Không đảm bảo exactly-once hoặc lịch sử liên tục khi mất mạng.

Tests loopback không thay thế kiểm thử NAT/firewall/VM, mạng chậm dài hạn hoặc
soak test nhiều giờ/ngày. API stats/state phục vụ diagnostics; Phase 04 cần API
snapshot trạng thái có đồng bộ nếu xây giao diện trên chúng.

## 23. Hướng dẫn máy thật và hai Ubuntu VM

### Admin Linux

1. Cập nhật source, vào repository và chạy `uv sync --locked`.
2. Chạy `ip -4 addr` và `ip route`; xác định IPv4 của máy Admin mà VM route tới
   được. `0.0.0.0` là bind trên mọi IPv4 interface, **không phải địa chỉ đích**.
3. Kiểm tra `ss -ltnp 'sport = :9000'`; xử lý xung đột port nếu đã có dịch vụ khác.
4. Kiểm tra hosts.toml có `server-01`, `server-02`, enabled=true.
5. Chạy `uv run python -m network_monitor.admin --config config/admin.toml`.
6. Xác nhận `ss -ltnp 'sport = :9000'`, xem `tail -f logs/admin.log`.

### Agent VM 01

1. Chuyển/cập nhật source, chạy `uv sync --locked`.
2. Sửa config/agent.toml: id=`server-01`, name=`Ubuntu Server 01`,
   server.host là IPv4 Admin vừa xác định, port=9000. Không đổi NAT/DHCP.
3. Kiểm tra `ip -4 addr`, `ip route`, `ip route get <ADMIN_IP>`.
4. Kiểm tra TCP nếu nc có sẵn: `nc -vz <ADMIN_IP> 9000`.
   Hoặc dùng standard library:

   ```bash
   uv run python -c 'import socket; s=socket.create_connection(("<ADMIN_IP>",9000),5); print(s.getpeername()); s.close()'
   ```

5. Chạy `uv run python -m network_monitor.agent --config config/agent.toml --connect`.
6. Xem `tail -f logs/agent.log`; phải có Registered with Admin và Admin registered ID.
   Để xem từng snapshot/heartbeat, tạm đặt logging.level="DEBUG" phía Admin rồi
   restart; kiểm tra ID/timestamp liên tục, sau đó trả INFO để hạn chế log.

### Agent VM 02

Lặp các bước trên với id=`server-02`, name=`Ubuntu Server 02`, cùng địa chỉ Admin.
Hai VM có thể cùng IP `10.0.2.15` trong NAT riêng; ID khác nhau vẫn phân biệt được.
Không dùng `10.0.2.15` như địa chỉ Admin. Không cần hai VM liên lạc với nhau.

### Recovery thủ công

Dừng Admin khi hai Agent chạy; quan sát retry logs. Khởi động lại Admin, xác nhận
hai ID register lại và DEBUG snapshots tiếp tục. Dừng một Agent, kiểm tra Agent
còn lại vẫn gửi. Ctrl+C dừng tất cả, kiểm tra `ss` và process không còn chạy.

Nếu lỗi: kiểm tra route, IP đích từ VM, firewall hiện tại và listening socket,
sau đó kiểm tra TCP connectivity. Lệnh nc kết nối không register nên server có
thể ghi disconnect/timeout, đây không phải lỗi collector. Không tự đổi firewall,
NAT, DHCP; không yêu cầu static IP, bridge, host-only hay port forwarding.
Địa chỉ Admin có thể đổi theo DHCP: cập nhật cấu hình khi cần.

## 24. Checklist

- [x] TCP client/server, protocol v1, UTF-8 JSON và length prefix.
- [x] Partial reads/sendall, EOF/deadline, size/JSON/schema validation.
- [x] Allowlist, register/ACK, duplicate ID và ID consistency.
- [x] Full schema 1 snapshot, collector/baseline không thay đổi.
- [x] Heartbeat/ACK/timeout, reconnect và Admin restart recovery.
- [x] Latest buffer hữu hạn, offline collection, hai transport connections.
- [x] Protocol error isolation, bounded workers, graceful shutdown.
- [x] Standalone CLI regression, tests mới, đo coverage và runtime.
- [x] README và một tài liệu bàn giao Phase 03; không tạo docs JSON riêng.
- [x] Không triển khai Phase 04/TUI, không commit/push.
- [ ] VM01 network verification thực tế.
- [ ] VM02 network verification thực tế.
- [ ] Recovery thực tế với Admin và hai VM.

## 25. Phase 04 readiness

`TCPServer(config, allowed_ids, on_metrics)` cung cấp callback envelope đã validate.
Có thể bổ sung Registry, Session Manager và Metrics Store trên transport này;
không phải thay protocol. Phase 04 cần định nghĩa callback lifecycle/status API,
đồng bộ state và retention, không dựa trực tiếp vào dict sessions nội bộ. Chỉ
chuyển trạng thái VM verification khi đã thực hiện checklist thực tế ở trên.

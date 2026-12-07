# Network Monitor

Ứng dụng giám sát nhiều máy Linux với Admin/Agent, Python 3.12 và src-layout.

- Phase 01: Project Initialization — đã hoàn thành.
- **Phase 02 — Implementation & Local Testing Completed, VM Runtime Verified.**
- Phase 03: TCP transport đã triển khai; xem kết quả local verification và VM checklist trong tài liệu bàn giao.
- Phase 04: Multi-Agent Manager, bounded metrics/history, read-only Data Provider và diagnostic CLI đã triển khai; local tests/benchmark 5 phút passed, VM verification pending.
- Phase 05: TUI Server Overview đã hoàn thành và được xác nhận trên hai VM.
- Phase 06: TUI Server Detail đã triển khai; manual VM verification đang chờ xác nhận.
- Phase 07–08: chưa triển khai.

Phase 02 thu thập System, CPU, RAM/Swap, Disk, Network và toàn bộ Process List
bằng psutil; xuất tóm tắt hoặc JSON Lines. Không cần Admin Server hay quyền root.

```bash
uv run python -m network_monitor.agent --config config/agent.toml
uv run python -m network_monitor.agent --config config/agent.toml --once
uv run python -m network_monitor.agent --config config/agent.toml --json
uv run python -m network_monitor.agent --config config/agent.toml --once --json
```

Xem [tài liệu Phase 02](docs/phase-02.md) để biết schema, đơn vị, giới hạn và
hướng dẫn tự kiểm tra. Kiến trúc ban đầu: [Phase 01](docs/phase-01.md).

## TCP network mode — Phase 03

```bash
uv sync --locked
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml
uv run python -m network_monitor.agent --config config/agent.toml --connect
```

Trước khi chạy network mode, sửa `[server].host` trong `config/agent.toml` thành
địa chỉ IPv4 thực tế của Admin mà VM truy cập được; không dùng `0.0.0.0` làm đích.
Mỗi VM dùng ID riêng `server-01` hoặc `server-02`, giữ nguyên NAT và DHCP.
`--connect` không kết hợp với `--once` hoặc `--json`; các lệnh standalone giữ nguyên.

```bash
uv run pytest
uv run pytest tests/integration
uv run pytest --cov=network_monitor --cov-report=term-missing
uv run python scripts/validate_phase03.py --seconds 300
uv run ruff check .
uv run ruff format --check .
```

Xem [Phase 03](docs/phase-03.md) cho protocol, benchmark, giới hạn và hướng dẫn
hai VM. Allowlist ID không phải authentication; chưa có TLS, không triển khai
trực tiếp trên Internet. Dừng bằng Ctrl+C hoặc SIGTERM.


## Multi-Agent System — Phase 04

Admin khởi tạo danh sách enabled Agents từ hosts.toml ngay khi startup, kể cả
Agent chưa từng kết nối. Session UUID ngăn dữ liệu/cleanup cũ ảnh hưởng reconnect.
Latest snapshot giữ full process list; Offline giữ snapshot cũ và đánh dấu STALE.
History mặc định 120 scalar samples/Agent; metrics_stale_after mặc định 5 giây,
độc lập heartbeat timeout. Không triển khai Textual trong phase này.

```bash
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml --status
# Có thể đổi chu kỳ diagnostics:
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml --status --refresh-interval 2
```

Diagnostics in NOT AVAILABLE / FRESH / STALE và history count, không in process
list. Runtime logs chuyển vào file cấu hình (mặc định logs/admin.log) để không xen
vào status output. Lệnh Admin không có --status vẫn giữ cách chạy Phase 03.

Hai máy ảo dùng cùng Agent command nhưng cấu hình ID riêng:

| Máy | [agent].id | [agent].name |
|---|---|---|
| VM 01 | server-01 | Ubuntu Server 01 |
| VM 02 | server-02 | Ubuntu Server 02 |

Trên mỗi VM, sửa config/agent.toml với ID tương ứng và [server].host là IPv4
Admin mà VM truy cập được, rồi chạy:

```bash
uv sync --locked
uv run python -m network_monitor.agent --config config/agent.toml --connect
```

Để thử hai Agent trên cùng máy, chuẩn bị config/agent-01.toml và
config/agent-02.toml với hai ID riêng, host=127.0.0.1; chạy hai terminal:

```bash
uv run python -m network_monitor.agent --config config/agent-01.toml --connect
uv run python -m network_monitor.agent --config config/agent-02.toml --connect
```

Cấu trúc mới:

```text
src/network_monitor/admin/
  __main__.py  server.py  manager.py  models.py  provider.py  diagnostics.py
src/network_monitor/common/
  config.py  events.py  models.py  protocol/
scripts/validate_phase04.py
tests/test_multi_agent.py
tests/test_admin_diagnostics.py
tests/integration/test_multi_agent_runtime.py
tests/integration/test_status_signals.py
```

```bash
uv run pytest
uv run pytest --cov=network_monitor --cov-report=term-missing
uv run pytest tests/integration
for run in 1 2 3 4 5; do
    uv run pytest tests/integration || break
done
uv run ruff check .
uv run ruff format --check .
git diff --check
uv run python scripts/validate_phase04.py --seconds 300
```

Runtime validation dùng hai Collectors và TCP loopback thật, dừng/khôi phục một
Agent, kiểm tra isolation, retained stale snapshot, history eviction và cleanup.
Chỉ in JSON ra stdout; không tạo báo cáo JSON trong docs/. CPU/RAM là số đo toàn
harness, không phải overhead riêng của Manager.

Xem [Phase 04](docs/phase-04.md) cho public Provider API, kết quả kiểm thử/benchmark,
quyết định kỹ thuật và checklist manual trên hai Ubuntu Server VM. Local TCP tests
không thay thế VM verification. NAT/DHCP giữ nguyên; chưa TLS/authentication.

Kết quả Phase 04: **287/287 tests passed**, coverage **99,74%**, integration
**5 × 64 passed**, Ruff check/format passed. Benchmark **300 giây** nhận **595
snapshots** từ hai Agent, 0 dropped/protocol/callback errors; history eviction và
thread/file descriptor cleanup passed. Số liệu chi tiết và phạm vi phép đo ở
[Phase 04 — Runtime benchmark](docs/phase-04.md#19-runtime-benchmark).


## TUI Server Overview — Phase 05

```bash
uv sync --locked
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml --tui
# Chu kỳ refresh mặc định 1 giây; có thể đổi bằng CLI:
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml --tui --refresh-interval 2
```

Overview hiển thị toàn bộ enabled Agents theo thứ tự hosts.toml, kể cả chưa từng
kết nối. Mỗi Server là một item ngang trong danh sách cuộn dọc; CPU/RAM/disk,
RX/TX, uptime, process count chỉ hiển thị số và đơn vị. Disk đại diện phân vùng
root `/`; không có dữ liệu root thì N/A. Network dùng IEC units (1024).

- Arrow Up/Down: chọn Server (dấu `>`).
- Enter: mở Server Detail của Agent được chọn, kể cả Server OFFLINE.
- q tại detail: quay lại, giữ selection và scroll; q tại Overview: thoát Admin.
- Ctrl+C: thoát an toàn, đóng TCPServer và khôi phục terminal.

Trên mỗi VM, cấu hình ID riêng server-01/server-02 và địa chỉ Admin truy cập được
qua NAT, rồi chạy Agent như cũ:

```bash
uv run python -m network_monitor.agent --config config/agent.toml --connect
# Theo dõi file log tại Admin trong terminal khác:
tail -f logs/admin.log
```

ONLINE/OFFLINE là trạng thái kết nối. Metrics FRESH/STALE/NOT AVAILABLE độc lập:
NOT AVAILABLE nghĩa là chưa có snapshot; STALE nghĩa là snapshot cũ (timeout,
OFFLINE hoặc thuộc session trước). Snapshot cuối vẫn hiển thị khi OFFLINE;
reconnect chỉ trở lại FRESH khi nhận snapshot mới. N/A khác giá trị thực bằng 0.
Console logging được tắt trong TUI, file logging giữ nguyên. --tui và --status
không thể dùng chung; default server mode và diagnostic CLI giữ nguyên.

Chu kỳ TUI dùng
--refresh-interval (mặc định 1.0), chưa đọc [tui].refresh_interval trong TOML.
Xem [Phase 05](docs/phase-05.md) cho kiến trúc, tests và checklist hai VM.

## TUI Server Detail — Phase 06

Trong Overview, chọn Agent bằng Up/Down rồi nhấn Enter. Dashboard gồm CPU ở
hàng trên, Memory/Disks ở hàng giữa, Network ở hàng dưới. Terminal nhỏ chuyển
sang bố cục cuộn dọc. CPU per-core và partitions có vùng cuộn riêng.

- `q`: quay về Overview, giữ Agent selection và scroll.
- `p`: chuyển Resource Dashboard / full Process List.
- `Left` / `Right`: chọn interface trước/sau; `All` là aggregate của Collector.
- `Tab`, `Up` / `Down`: chuyển focus và cuộn nội dung.
- Trong Process View: `c` sort CPU giảm dần, `m` sort Memory giảm dần;
  Up/Down chọn process, Page Up/Page Down cuộn bảng, Left/Right cuộn ngang.
- `Ctrl+C`: thoát Admin an toàn; `q` tại Overview cũng thoát ứng dụng.

Biểu đồ dùng bounded history hiện có, không thêm sample khi UI refresh.
Network charts luôn ghi **aggregate**, ngay cả khi số liệu hiện tại bên phải
đang hiển thị một interface. Các session có khoảng ngắt; snapshot và history
được giữ khi Agent OFFLINE. CPU model/temperature không có trong schema v1.

Admin và Agent tiếp tục dùng các lệnh startup phía trên; không thay đổi cấu hình
NAT/DHCP hay protocol. Xem [Phase 06](docs/phase-06.md) cho thiết kế, thuật toán,
kết quả automated tests và checklist manual còn chờ xác nhận trên hai VM.

# Network Monitor — Phase 05: TUI Server Overview

## Objectives and status

Triển khai presentation của Admin với Textual, dùng hạ tầng Phase 01–04.
Implementation và automated validation được ghi bên dưới; **chưa xác nhận
manual verification trên hai Ubuntu Server VM**, nên chưa đánh dấu toàn Phase
05 hoàn tất. Không commit/push tự động.

## Technology stack and repository findings

Python 3.12.16, uv, Textual 8.2.8, Textual CSS, psutil phía Agent, TCP,
multithreading, JSON, TOML, pytest 9.2.0, Ruff. Textual đã có trong pyproject.toml
và uv.lock; không thêm dependency hay framework. Baseline thực chạy: 289 passed.
Git sạch trước triển khai. Tài liệu cũ README ghi 287 tests và VM pending của
Phase 04; yêu cầu hiện tại xác nhận Phase 04 đã được kiểm thử VM, nhưng phiên
này không thực hiện lại VM verification.

Các API thực tế: get_overview() trả Overview.agents và Overview.summary;
AgentOverview chứa AgentRecord, scalar metrics và disk_partitions. Disk schema
sử dụng mount_point. TCPServer.start() bind/listen đồng bộ, khởi động accept
thread rồi trả về; không cần thêm worker quanh server.start().

## Architecture and project structure

```text
Agents → TCPServer → MultiAgentManager → DataProvider → NetworkMonitorApp
                                                       └ OverviewScreen
                                                         ├ summary Static
                                                         └ ListView → ServerItem
                                                       └ DetailScreen (stack)
```

- tui/app.py: App, hai Screen, ServerItem; gộp các thành phần nhỏ để dễ bảo trì.
- tui/formatting.py: percentage, disk, network, uptime, age, freshness, safe text.
- tui/styles.tcss: stylesheet tương đối với module App, không theo cwd.
- admin/__main__.py: explicit --tui và sở hữu duy nhất lifecycle TCPServer.
- tests/tui/: formatting, overview/navigation/refresh, lifecycle CLI.
- tests/integration/test_tui_runtime.py: hai TCP loopback sessions vào UI.
- tests/integration/test_tui_signals.py: subprocess Admin trong pseudo-terminal.
- README.md, docs/phase-05.md: sử dụng và bàn giao.
- .gitignore: cho phép tài liệu Phase 05 mới được thấy trong Git (docs vốn bị ignore).

Không sửa Collector, provider, manager, protocol v1, snapshot schema v1,
heartbeat/reconnect logic hoặc Agent CLI.

## UI design

Header một dòng, Global Summary, ListView cuộn dọc, footer một dòng.
Mỗi Agent là item toàn chiều rộng, border xám, background tối, chữ sáng.
Dòng đầu là dấu chọn `>`, configured display name, ONLINE/OFFLINE; tiếp theo là
ID và hostname. Metrics CPU, RAM, DISK, RX, TX nằm ngang và wrap khi thiếu chỗ.
Dòng cuối chứa uptime, process count, freshness và last received age.

ONLINE/FRESH xanh, OFFLINE đỏ, STALE vàng, unavailable xám; metrics trung tính.
Không progress bar, gauge, sparkline, chart hay threshold coloring.
Static có chiều cao tự động để wrap không chồng lấn. Tests chạy 80×24, 100×30,
120×40, 160×50 và resize về 80×24. Empty state hiển thị hướng dẫn hosts.toml;
phím điều hướng/Enter không gây lỗi khi registry rỗng.
Remote/config text được loại control characters và đưa vào Rich Text literal,
không parse markup từ tên máy.

## DataProvider and formatting

Mỗi refresh gọi đúng một get_overview(), dùng summary và agents của cùng view.
Không đọc snapshots đầy đủ, process items hoặc history; không gọi socket/psutil
hay tính lại connection/freshness. Detail dùng get_agent(agent_id) để cập nhật
identity/status. Registry cố định trong một phiên Admin, đúng thiết kế Phase 04.

| Metric | Semantics |
|---|---|
| CPU/RAM | Một chữ số thập phân; None → N/A, 0 → 0.0% |
| DISK | usage_percent của partition mount_point `/`; thiếu root/value → N/A |
| RX/TX | network_receive_bps/network_transmit_bps do Agent tính sẵn |
| Units | B/s, KiB/s, MiB/s, GiB/s, TiB/s; hệ số 1024 |
| Uptime | Giây, phút/giây, giờ/phút, ngày/giờ |
| Age | metrics_age từ provider, <60s một số lẻ, ≥60s phút |
| Process count | Số scalar từ overview; None → N/A |

Không lấy trung bình phần trăm disk. OFFLINE vẫn giữ snapshot, hiển thị STALE.
ONLINE chưa snapshot là NOT AVAILABLE. Reconnect còn snapshot session cũ vẫn
STALE tới snapshot mới. Freshness không được suy luận từ timestamp Agent.

## Refresh, navigation and selection

Textual set_interval mặc định 1.0s. Cập nhật Static trên các item đã mount;
không rebuild screen/list mỗi giây. Luôn refresh age/freshness kể cả revision
không đổi. Không giữ thêm history, queue hoặc thread cho widget/Agent.

ListView xử lý Up/Down/Enter, giới hạn đầu/cuối và scroll tới item được chọn.
Overview lưu selected_agent_id; mapping widget theo ID, không dùng index làm
định danh Agent. Screen stack giữ nguyên Overview, selection, scroll khi mở
Detail bằng Enter rồi q quay về. q tại Overview thoát App; Ctrl+C là App binding.
Detail chỉ identity/status và thông báo Phase 06, footer q Back. Networking tiếp
tục trong khi đổi screen. Timer thuộc Screen; Overview dừng timer khi unmount,
Textual dọn timers/message pumps khi App đóng.

## Lifecycle, logging, configuration and CLI

CLI load configs → manager → provider → TCPServer → start → App.run(). Bind lỗi
trả ERROR và exit code 2 trước khi App được tạo. finally stop server/join workers,
đóng listener và restore signal handlers, kể cả App.run() ném exception.
Textual khôi phục terminal; CLI không có server loop blocking trong UI event loop.
SIGTERM gọi App.exit; Ctrl+C dùng native Textual handling. Không có restart server
khi push/pop screen. Console handler được silence bằng helper diagnostics hiện
có, file log giữ nguyên. Default/status không đổi hành vi.

```bash
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml --tui
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml --tui --refresh-interval 2
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml --status
uv run python -m network_monitor.agent --config config/agent.toml --connect
tail -f logs/admin.log
```

--status và --tui mutually exclusive. --refresh-interval phải hữu hạn và >0;
CLI default 1.0s, chưa đọc [tui].refresh_interval. Không đổi config validation.

## Testing results

Kết quả cuối thực chạy:

| Command | Result |
|---|---|
| uv sync --locked | Passed; 35 packages resolved, 34 checked |
| uv run ruff check . | All checks passed |
| uv run ruff format --check . | 59 files already formatted |
| uv run pytest -x --tb=short | 323 passed in 76.67s |
| git diff --check | Passed |
| uv build --wheel --out-dir /tmp/network-monitor-phase05-wheel | Passed |

289 regression tests còn nguyên, thêm 34 tests. Wheel chứa tui/styles.tcss;
smoke test bằng package trích từ wheel chạy từ /tmp, headless 80×24, load CSS,
kiểm tra items không chồng nhau, selection và q: passed.

Baseline: 289 tests passed in 21.74s. Các tests mới dùng asyncio.run + App.run_test
và Pilot (không thêm pytest-asyncio), clock chỉ thay trong manager để không làm
sai Textual timers. Tests kiểm tra missing/zero/IEC/root disk, config order,
unconnected/offline, summary, refresh, stale khi revision không đổi, reconnect,
selection, widget identity, empty state, scrolling, resize và điều hướng.

TCP loopback tự động kiểm tra hai Agent độc lập, disconnect/reconnect và thread/
socket cleanup. Pseudo-terminal thực chạy Admin với q, Ctrl+C, SIGTERM, kiểm tra
khôi phục termios, không traceback/console log xen UI và bind lại port thành công.
Đây là local automated runtime verification, không phải VM manual verification.
Không chạy benchmark 300s hay đo coverage threshold trong Phase 05.

Lỗi phát hiện/sửa trong quá trình triển khai: dùng đúng disk key mount_point;
Ruff yêu cầu ClassVar cho bindings; cấu hình test PTY cần [monitor]. Sandbox
chặn sockets/cache uv nên validation TCP/uv chạy qua quyền được cấp; không skip
hoặc vô hiệu hóa tests. Không phát hiện lỗi cần sửa hạ tầng Phase 01–04.

## Manual VM verification — pending

Giữ NAT/DHCP hiện tại; mỗi VM cấu hình ID riêng server-01/server-02 và
[server].host là IP Admin truy cập được. Không dùng 0.0.0.0 làm đích Agent.

- [ ] Chạy Admin --tui; hai Agent ban đầu OFFLINE/NOT AVAILABLE.
- [ ] Chạy server-01 bằng Agent command; xác nhận ONLINE/FRESH và metrics đổi.
- [ ] Chạy server-02; hai Agent cập nhật độc lập.
- [ ] Up/Down chọn từng Agent, Enter mở đúng detail, q quay lại giữ selection.
- [ ] Dừng server-01; xác nhận OFFLINE/STALE, giữ snapshot và age tăng.
- [ ] Xác nhận server-02 tiếp tục cập nhật.
- [ ] Khởi động lại server-01; reconnect STALE tới khi có snapshot mới FRESH.
- [ ] Resize 80×24, 100×30, 120×40, 160×50; kiểm tra wrap/scroll/readability.
- [ ] q tại Overview; Admin thoát, terminal bình thường.
- [ ] Chạy lại Admin; port không bị process cũ giữ.
- [ ] Kiểm tra file logs/admin.log và ghi người/ngày xác nhận thực tế.

## Completion checklist and limitations

- [x] Textual Overview, Global Summary, toàn bộ enabled Agents theo config order.
- [x] Items ngang xếp dọc, metrics số/units, missing N/A, không charts.
- [x] Refresh, connection/freshness riêng, retained offline snapshot.
- [x] Native navigation/detail placeholder/selection/scroll/resize/empty state.
- [x] CLI lifecycle và console/file logging integration.
- [x] 323 tests, Ruff check/format, locked sync, wheel packaging passed.
- [x] Tests mới, documentation và manual instructions.
- [ ] Manual two-VM verification được người phát triển xác nhận.

Chưa hot reload hosts, full Detail, historical charts, process list, remote
commands, database, TLS/authentication hoặc deployment automation. UI có chi phí
refresh tuyến tính theo enabled Agents; không benchmark tải trong phase này.

## Next phase

Phase 06 phát triển DetailScreen nhận Agent ID hiện có, dùng public provider
get_agent_detail/get_history theo nhu cầu. Giữ quyền sở hữu networking tại CLI,
Overview đơn giản và không thêm dữ liệu history trùng lặp vào App.

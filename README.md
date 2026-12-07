# Network Monitor

Ứng dụng giám sát nhiều máy Linux với Admin/Agent, Python 3.12

```bash
uv run python -m network_monitor.agent --config config/agent.toml
uv run python -m network_monitor.agent --config config/agent.toml --once
uv run python -m network_monitor.agent --config config/agent.toml --json
uv run python -m network_monitor.agent --config config/agent.toml --once --json
```

## TCP network mode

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

## Multi-Agent System 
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


## TUI Server Overview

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

## TUI Server Detail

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
NAT/DHCP hay protocol. 

### Development mode

Install uv using the [official Linux installer](https://docs.astral.sh/uv/getting-started/installation/):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
# Open a new shell, then from the repository:
uv python install 3.12
uv sync --locked
uv run python -m network_monitor.admin --help
uv run python -m network_monitor.agent --help
```

Set Agent `[server].host` to the Admin's reachable numeric IPv4 (never `0.0.0.0`),
set unique `[agent].id` values `server-01` / `server-02`, and ensure both IDs are
enabled in Admin `config/hosts.toml`. Keep the working NAT/DHCP configuration.

```bash
# Admin, interactive terminal in repository:
uv run python -m network_monitor.admin --config config/admin.toml --hosts config/hosts.toml --tui
# Each VM, foreground development mode (Ctrl+C stops):
uv run python -m network_monitor.agent --config config/agent.toml --connect
# Optional local collection check:
uv run python -m network_monitor.agent --config config/agent.toml --once --json
```

Default CLI config paths and relative `[logging].file` paths follow the current
working directory. Explicit absolute config/log paths support execution anywhere.
Admin `[server].host="0.0.0.0"` listens on all IPv4 interfaces; default TCP port is
9000. Collection, heartbeats and reconnection use the existing TOML fields listed
in [the configuration reference](docs/phase-07.md#configuration-reference).
TUI refresh uses `--refresh-interval` (default 1 second); `[tui].refresh_interval`
is currently not consumed. Run only on a trusted network: there is no TLS or
cryptographic authentication.

### Wheel deployment

```bash
# Build once from the repository; keep uv.lock unchanged:
uv build
uv export --locked --no-dev --no-emit-project --format requirements-txt --output-file /tmp/network-monitor-runtime.txt
# Example unprivileged installed Admin environment:
uv venv --python 3.12 /tmp/network-monitor-admin
uv pip install --python /tmp/network-monitor-admin/bin/python --requirement /tmp/network-monitor-runtime.txt dist/networkmonitor-0.1.0-py3-none-any.whl
# Supply absolute paths to your prepared configuration files:
/tmp/network-monitor-admin/bin/python -m network_monitor.admin --config "$PWD/config/admin.toml" --hosts "$PWD/config/hosts.toml" --tui
```

The Wheel and sdist contain all runtime modules and `tui/styles.tcss`. Example
`config/*.toml`, the service unit and verification scripts are distributed
**separately from both archives**, using the repository/deployment bundle. Do not
expect installation to create `config/` in the working directory. The existing
`networkmonitor` console command is the Agent CLI; Admin uses `python -m`.
Use a persistent directory instead of `/tmp` for an actual Admin installation.

For each VM, follow [the exact systemd installation procedure](docs/phase-07.md#systemd-installation-on-both-vms):
install the Wheel into `/opt/network-monitor/.venv` using a system-accessible
Python 3.12, prepare root-owned config readable by the `network-monitor` account,
and make `/opt/network-monitor/logs` writable by that account. Install
[deploy/systemd/network-monitor-agent.service](deploy/systemd/network-monitor-agent.service)
only after those steps:

```bash
sudo install -m 0644 deploy/systemd/network-monitor-agent.service /etc/systemd/system/network-monitor-agent.service
sudo systemd-analyze verify /etc/systemd/system/network-monitor-agent.service
sudo systemctl daemon-reload
sudo systemctl enable --now network-monitor-agent
systemctl status network-monitor-agent --no-pager
journalctl -u network-monitor-agent -f
sudo systemctl stop network-monitor-agent
sudo systemctl start network-monitor-agent
sudo systemctl restart network-monitor-agent
sudo systemctl disable --now network-monitor-agent
```

`Restart=on-failure` recovers an unexpected process failure. Admin unavailability
is handled inside the living Agent by TCP reconnection; a deliberate `systemctl
stop` remains stopped. Boot ordering does not guarantee the Admin is reachable.
Do not run a manual Agent and the service simultaneously with the same ID.
The Admin TUI runs interactively and is not installed as a service.
See the guide for removal commands and controlled crash/reboot verification.

### Validation

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest -x --tb=short
uv run pytest -x --tb=short --cov=network_monitor --cov-report=term-missing
git diff --check
uv build
```

### Deployment troubleshooting

| Symptom | Check / action |
|---|---|
| Cannot connect to Admin | Check Agent `[server].host` numeric IPv4 and matching `port`; `ss -ltn` on Admin, `nc -vz ADMIN_IPV4 9000` from each VM if nc is installed. Preserve existing networking. |
| Agent ID rejected | Check `[[hosts]].id` / `enabled` and unique `[agent].id`; stop any manual duplicate. ID allowlisting is not authentication. |
| OFFLINE | Inspect service status, logs and reachability. Agent retries automatically while Admin is unavailable. |
| STALE | Check collection/log errors, `metrics_stale_after`, and new-session snapshots. Heartbeats alone do not make metrics fresh; retained data is intentional. |
| Missing configuration | Use explicit absolute `--config` and Admin `--hosts` paths; startup configuration errors exit 2. |
| Service cannot read config | `sudo -u network-monitor test -r /opt/network-monitor/config/agent.toml`; check directory traversal and group ownership. |
| Service cannot write logs | `sudo -u network-monitor test -w /opt/network-monitor/logs`; use an absolute file path within that directory. |
| systemd cannot execute Python | Check `/opt/network-monitor/.venv/bin/python --version` as the service account; recreate the venv with system Python if a symlink points into a private home directory. |
| Missing TUI CSS | Reinstall the Wheel; check `importlib.resources.files('network_monitor.tui').joinpath('styles.tcss').is_file()` under the installed Python. |

Admin logs follow `[logging].file` (`logs/admin.log` in the source example), with
console logging suppressed in TUI/status modes. Agent console logs go to the
journal under systemd and file logs rotate at 5 MiB with three backups.

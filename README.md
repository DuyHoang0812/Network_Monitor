# Network Monitor

Ứng dụng giám sát nhiều máy Linux với Admin/Agent, Python 3.12 và src-layout.

- Phase 01: Project Initialization — đã hoàn thành.
- **Phase 02 — Implementation & Local Testing Completed, VM Runtime Verified.**
- Phase 03: TCP transport đã triển khai; xem kết quả local verification và VM checklist trong tài liệu bàn giao.
- Phase 04–08: chưa triển khai.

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

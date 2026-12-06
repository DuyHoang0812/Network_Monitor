# Network Monitor

Ứng dụng giám sát nhiều máy Linux với Admin/Agent, Python 3.12 và src-layout.

- Phase 01: Project Initialization — đã hoàn thành.
- **Phase 02 — Local Testing Passed, Pending VM Validation.**
- Phase 03 trở đi: chưa triển khai; chờ xác nhận kiểm thử Phase 02.

Phase 02 thu thập System, CPU, RAM/Swap, Disk, Network và toàn bộ Process List
bằng psutil; xuất tóm tắt hoặc JSON Lines. Không cần Admin Server hay quyền root.

```bash
uv run python -m network_monitor.agent --config config/agent.toml
uv run python -m network_monitor.agent --config config/agent.toml --once
uv run python -m network_monitor.agent --config config/agent.toml --json
uv run python -m network_monitor.agent --config config/agent.toml --once --json
```

Xem [tài liệu Phase 02](docs/phase-02.md) để biết schema, đơn vị, giới hạn và
hướng dẫn tự kiểm tra. Kiến trúc ban đầu: [Phase 01](docs/phase1.md).

Kết quả kiểm thử cục bộ: [Phase 02 Testing](docs/phase-02-testing.md).

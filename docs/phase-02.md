# Phase 02 — System Metrics Collector

**Phase 02 — Local Testing Passed, Pending VM Validation.**

Collector đã được kiểm thử cục bộ bằng unit/integration tests và kiểm tra CLI thực tế.
Kết quả, các bản sửa lỗi và phép đo được ghi trong [Phase 02 Testing](phase-02-testing.md).
Hai Ubuntu VM chưa được xác minh; Phase 03 chưa triển khai.

## Module

```text
src/network_monitor/
├── __init__.py
├── admin/__init__.py
├── agent/
│   ├── __init__.py
│   ├── __main__.py
│   └── collector/
│       ├── __init__.py
│       ├── _support.py
│       ├── system.py
│       ├── cpu.py
│       ├── memory.py
│       ├── disk.py
│       ├── network.py
│       ├── process.py
│       └── collector.py
├── common/
│   ├── __init__.py
│   ├── config.py
│   └── models.py
└── tui/__init__.py
```

- `system.py`: cache hostname, OS từ os-release, kernel, architecture, boot time;
  lấy lại IP và uptime mỗi snapshot. Chọn primary IPv4 từ interface đang up,
  ưu tiên default route có metric nhỏ nhất trong `/proc/net/route`, sau đó chọn
  interface IPv4 không loopback theo thứ tự tên. Không mở socket hay truy vấn DNS.
- `cpu.py`: tính phần trăm từ chênh lệch `psutil.cpu_times()` tổng và từng core;
  baseline thuộc instance, không phụ thuộc thread-local baseline của cpu_percent.
  Linux guest/guest_nice không cộng trùng; idle bao gồm iowait.
- `memory.py`: giữ nguyên ý nghĩa virtual_memory/swap_memory của psutil.
- `disk.py`: partitions, disk_usage, bộ đếm từng device và tốc độ thực tế.
  Tổng I/O cộng các whole block devices không có slaves trong sysfs, bỏ partitions
  và loop devices để tránh đếm cùng I/O nhiều lần ở tầng partition/LVM/RAID/loop.
  `devices` vẫn giữ mọi device mà psutil cung cấp; không cộng toàn bộ map này lại.
- `network.py`: thông tin địa chỉ, link, bộ đếm và baseline từng interface;
  totals loại loopback (nhận diện bằng flags/địa chỉ), không hardcode tên interface.
- `process.py`: process_iter tái sử dụng Process object; kiểm tra is_running để
  phát hiện PID reuse, baseline CPU theo `(pid, create_time)`, dọn baseline mỗi lượt.
  `items` giữ danh sách đầy đủ đọc được, `top_cpu`/`top_memory` tối đa 10 process có
  số liệu tương ứng. `collect(sort_by="cpu" | "ram" | "pid")` hoặc
  `sort_processes(items, by=...)` trả danh sách được sắp xếp; mặc định PID tăng dần.
  Không đọc cmdline, environment hoặc dữ liệu nhạy cảm ngoài phạm vi yêu cầu.
- `collector.py`: tổng hợp từng phần tuần tự, cách ly lỗi, callback nhận snapshot,
  monotonic deadlines, Event.wait để dừng; bỏ deadline trễ thay vì chạy dồn.
- `_support.py`: công thức delta và collection_errors; cùng loại lỗi chỉ log tối đa
  một lần mỗi 60 giây, trạng thái chẩn đoán không tăng theo số PID/device.
- `common/models.py`: dataclasses schema v1, to_dict(), to_json().
- `common/config.py`: tomllib, validation, logging stderr + rotating file (5 MiB,
  3 bản lưu), tự tạo thư mục log; không tạo handler trùng khi cấu hình lại.
- `agent/__main__.py`: argparse, summary, JSON Lines, Ctrl+C qua signal flag
  (không raise giữa Event.wait), khôi phục handler cũ và mã thoát.

`pyproject.toml` giữ nguyên dependencies, khai báo build module `network_monitor`
và sửa console entry point `networkmonitor` sang CLI Agent. Package dùng đúng
`src/network_monitor` để chạy được đường dẫn module đã thống nhất.

## Schema snapshot

```text
SystemMetricsSnapshot
├── schema_version = 1
├── agent_id, agent_name
├── timestamp (UTC ISO 8601, offset +00:00)
├── system: SystemInfo
│   └── hostname, os_name, os_version, kernel_version, architecture,
│       ip_addresses, primary_ip, boot_time, uptime_seconds
├── cpu: CPUMetrics
│   └── usage_percent, per_core_percent, physical_cores, logical_cores,
│       frequency_{current,min,max}_mhz, load_average_{1m,5m,15m}
├── memory: MemoryMetrics
│   ├── ram: total_bytes, used_bytes, available_bytes, free_bytes,
│   │        cached_bytes, buffers_bytes, usage_percent
│   └── swap: total_bytes, used_bytes, free_bytes, usage_percent
├── disk: DiskMetrics
│   ├── partitions[]: device, mount_point, filesystem_type,
│   │                total_bytes, used_bytes, free_bytes, usage_percent
│   ├── io: read_bytes, write_bytes, read_count, write_count,
│   │       read_speed_bps, write_speed_bps
│   └── devices: {device_name: DiskIOMetrics}
├── network: NetworkMetrics
│   ├── interfaces[]: name, ipv4_addresses, ipv6_addresses, mac_address,
│   │                is_up, mtu, link_speed_mbps, bytes_sent, bytes_received,
│   │                packets_sent, packets_received, upload_speed_bps,
│   │                download_speed_bps
│   ├── totals: bytes_sent, bytes_received, upload_speed_bps, download_speed_bps
│   └── primary_interface
├── processes: ProcessMetrics
│   ├── total_processes, running_processes, sleeping_processes,
│   │   stopped_processes, zombie_processes, other_processes
│   ├── items[]: pid, ppid, name, username, status, cpu_percent, memory_percent,
│   │           memory_rss_bytes, memory_vms_bytes, num_threads, create_time
│   ├── top_cpu[]: ProcessInfo
│   └── top_memory[]: ProcessInfo
└── collection_errors: {component_or_category: message}
```

Các section luôn tồn tại, khi một collector lỗi toàn bộ thì giữ model có trường
`None`. Danh sách/map không đọc được là `null`, danh sách/map đọc thành công nhưng
rỗng là `[]`/`{}`. Một partition đọc usage thất bại vẫn giữ metadata và usage null.
Thông tin process bị hạn chế quyền có thể chỉ còn PID hoặc một số trường.

Snapshot.to_dict() tạo dict độc lập, không chứa đối tượng psutil; to_json() dùng
allow_nan=False. NaN/Infinity được chuẩn hóa thành null khi chuyển đổi, không phát
ra token JSON không hợp lệ. collection_errors là lỗi của lượt thu thập hiện tại,
không phải lịch sử. Lỗi baseline được log, lượt tiếp theo sẽ thử lại.

## Đơn vị và cách đọc

| Dữ liệu | Đơn vị / ý nghĩa |
|---|---|
| Dung lượng, bộ đếm byte | bytes, không đổi đơn vị trong collector |
| Tất cả trường `*_speed_bps` | **bytes/second**, không phải bits/second |
| link_speed_mbps | Megabits/second; null nếu driver không biết |
| frequency_*_mhz | MHz; null khi thiếu/không dương |
| boot_time, create_time | Unix epoch seconds |
| uptime_seconds | giây từ /proc/uptime, fallback wall clock trừ boot time |
| CPU tổng / từng core | phần trăm 0–100, tính theo CPU time delta |
| Process cpu_percent | 100% tương ứng một logical CPU, có thể vượt 100% |
| RAM/swap/process memory_percent | phần trăm theo psutil |
| Load average | số tác vụ trung bình, không phải phần trăm |
| MTU | bytes |

`used_bytes`, `free_bytes`, `available_bytes` RAM có ý nghĩa riêng của psutil,
không ép `used = total - free`. Máy không có swap có số 0 thực do psutil trả về.
Running là running; sleeping gồm sleeping/disk-sleep; stopped gồm stopped/tracing-stop;
zombie là zombie; trạng thái còn lại hoặc không đọc được được tính vào other.
Process biến mất trong lúc đọc bị bỏ qua; tổng là số process ghi nhận được trong
lượt lấy mẫu, không bảo đảm nguyên tử với /proc đang thay đổi.

Tốc độ dùng delta bytes / delta monotonic seconds. Khi chưa có baseline, counter
bị giảm/reset hoặc device/interface mới xuất hiện, tốc độ tương ứng là null;
không ép thành 0 hoặc tạo số âm. Sau một mẫu mới, baseline được cập nhật bình thường.
Khi tập device/interface dùng cho totals thay đổi, tốc độ tổng là null một lượt.

## Cấu hình và chạy

Chạy từ thư mục gốc repository, Python 3.12, dependencies Phase 01 đã cài:

```bash
uv run python -m network_monitor.agent --config config/agent.toml
uv run python -m network_monitor.agent --config config/agent.toml --once
uv run python -m network_monitor.agent --config config/agent.toml --json
uv run python -m network_monitor.agent --config config/agent.toml --once --json
```

`--once` đợi một interval sau khi khởi tạo baseline rồi xuất đúng một snapshot.
Các process mới trong khoảng đợi có thể vẫn chưa có baseline CPU.
JSON liên tục: mỗi snapshot là một dòng JSON độc lập; INFO/WARNING/ERROR đi stderr
và file, không xen vào stdout. Nhấn Ctrl+C để dừng. Mã thoát: 0 khi dừng bình thường,
2 khi config/logging không hợp lệ, 1 khi lỗi nghiêm trọng khi collection/output.

Cấu hình đọc `[agent].id`, `[agent].name` là chuỗi không rỗng; `[collector].interval`
là trường bắt buộc, số hữu hạn > 0. Constructor Python vẫn mặc định interval=1.0. Các section `[server]` và
`[connection]` được giữ nguyên và chưa sử dụng. `[logging].level` hỗ trợ DEBUG,
INFO, WARNING, ERROR, CRITICAL; đường dẫn file tương đối tính từ working directory.
Trên VM thứ hai, người dùng tự đặt ID/name riêng `server-02`; IP NAT có thể giống
VM thứ nhất mà không ảnh hưởng định danh Agent.

## Tích hợp về sau

`SystemMetricsCollector(agent_id, agent_name, interval=1.0)` prime baseline ngay
khi khởi tạo và không sleep. `collect()` lấy mẫu tức thời, không đợi interval;
người gọi phải để đủ thời gian giữa các lần lấy mẫu để số đo có ý nghĩa.
`run(on_snapshot, stop_event=None)` đợi interval đầu tiên rồi gọi callback tuần tự,
không tạo thread. Một instance dùng cho một sampling worker; collect có lock để
tránh hai lượt lấy mẫu đồng thời, run từ chối chạy hai vòng lặp cùng instance.
Nếu dùng worker thread, người gọi tạo thread và truyền threading.Event để dừng.
Callback chạy đồng bộ; lỗi callback được truyền ra ngoài để tầng vận chuyển xử lý.
Dừng Event không ngắt một lệnh psutil/callback đang chạy, mà dừng ở ranh giới lượt.
Không có phụ thuộc Admin, TCP hoặc Textual trong collector.

## Người dùng tự kiểm tra

1. Trên máy thật và từng Ubuntu VM, chạy `--once`, rồi `--once --json`; kiểm tra
   agent_id/name theo config, timestamp UTC, schema_version=1 và các section.
2. Chạy `--json` liên tục, xác nhận một dòng/một JSON, uptime tăng, không có NaN,
   Infinity hay log trong stdout; có thể chuyển stdout sang file `.jsonl` để đọc.
3. Đối chiếu CPU/RAM/process với btop hoặc công cụ hệ thống có sẵn. Khoảng lấy mẫu
   và định nghĩa CPU/process/RAM có thể khác nhau; không đòi hai mẫu bằng tuyệt đối.
4. Quan sát read/write và upload/download khi có workload thực; tốc độ >= 0 hoặc
   null khi cần baseline. Kiểm tra loopback không làm tăng network totals.
5. Quan sát máy không swap, VM không có frequency, process giới hạn quyền,
   process kết thúc, thay đổi interface/mount trong thao tác quản trị thông thường.
   Collector phải tiếp tục và ghi nhận lỗi cục bộ; không cần cấp quyền root.
6. Chạy liên tục lâu hơn, dùng Ctrl+C, xem logs/agent.log; xác nhận log không chứa
   snapshot mỗi giây, có log dừng và cảnh báo lặp được hạn chế.
7. Chạy lại bộ kiểm thử Phase 01 và Phase 02:

```bash
uv run pytest -v
uv run pytest --cov=network_monitor --cov-report=term-missing
uv run ruff check .
uv run ruff format --check .
```

Các lệnh kiểm thử đã được chạy cục bộ; xem báo cáo kết quả chi tiết. Chạy lại CLI
trên server-01 và server-02 trước khi xác nhận hoàn tất Phase 02.

## Giới hạn

- Linux /proc và /sys là nguồn hỗ trợ phát hiện route, uptime và disk topology.
  Nếu sysfs không đọc được, disk totals null; dữ liệu từng device vẫn được giữ.
- Tổng disk I/O phản ánh tầng block device nền; không phải tổng dung lượng các
  filesystem. Không cộng các partition usage thành một tổng dung lượng giả.
- Network totals cộng mọi interface không loopback; bridge/veth/tunnel có thể
  phản ánh cùng luồng ở nhiều tầng. Đây không phải phép đo băng thông Internet.
- Địa chỉ IP bao gồm loopback để cung cấp đầy đủ dữ liệu; primary_ip bỏ loopback.
  Primary interface khi không có default route là lựa chọn cục bộ mang tính ưu tiên.
- Frequency, physical cores, link speed, các trường process và Disk I/O có thể
  không khả dụng do VM/kernel/driver/quyền truy cập. Giá trị null là bình thường.
- Snapshot lấy tuần tự, không nguyên tử giữa mọi thành phần; process list đầy đủ
  có chi phí tỷ lệ với số process, nên lượt chậm có thể bỏ một hoặc nhiều deadline.
- CPU temperature là tùy chọn và chưa triển khai.
- Chưa có TCP server/client/framing, heartbeat/reconnect, registry/multi-agent,
  Admin Dashboard, Textual TUI, lưu lịch sử/database/HTTP API hoặc systemd deployment.

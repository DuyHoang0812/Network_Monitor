# Phase 02 — Testing, Debugging & Validation

**Phase 02 — Local Testing Passed, Pending VM Validation.**

Kiểm thử ngày 2026-12-06 trên Linux hiện tại. Chưa kiểm thử server-01/server-02;
không triển khai Phase 03, không thay đổi network/OS, không sudo, không commit/push.

## Môi trường

- Python **3.12.16**, psutil **7.2.2**, pytest **9.2.0**, pytest-cov **7.1.0**.
- Linux kernel **7.0.0-44-generic**, x86_64, Intel i7-7700HQ,
  4 physical cores / 8 logical CPUs; RAM **16,522,276,864 bytes**.
- `uv sync` thành công: resolved 35 packages, checked 34 packages.
- `import network_monitor` trỏ đúng `src/network_monitor/__init__.py`.
  psutil/Textual import thành công; module CLI và console entry point đều chạy.
- Cache uv ngoài workspace và syscall đọc interface bị sandbox hạn chế;
  các lần kiểm thử chính chạy với quyền thực thi đã được cho phép, không cần root.
- Có sẵn hostname, uname, lscpu, free, df, ip, ps; không cài system package.

## Chiến lược và cấu trúc tests

Unit tests dùng monkeypatch/Mock, clock xác định, fixture counter/topology/process;
không dựa vào mức sử dụng tài nguyên tức thời. Integration tests chạy subprocess
có timeout/finally cleanup, dùng metrics hệ thống thật. Tests Phase 01 giữ nguyên
assertion, chỉ sắp xếp imports và format để tuân thủ Ruff.

```text
tests/
├── conftest.py
├── test_environment.py
├── test_config.py
├── test_models.py
├── test_agent_cli.py
├── collector/
│   ├── test_support.py
│   ├── test_system.py
│   ├── test_cpu.py
│   ├── test_memory.py
│   ├── test_disk.py
│   ├── test_network.py
│   ├── test_process.py
│   └── test_collector.py
└── integration/
    └── test_agent_runtime.py
scripts/
└── validate_phase02.py
```

Các nhánh được kiểm tra: caching và refresh System, fallback os-release/boot/uptime,
route metric, loopback/IPv6, CPU time delta và topology thay đổi, VM thiếu frequency,
RAM giữ semantics psutil/no swap, disk partition permission/disappearance,
whole-device/partition/LVM/loop filtering, network reset/hotplug/bridge/veth/tunnel,
`nowrap=False`, PID reuse, process >100% CPU, process hạn chế quyền/biến mất,
full list và top sorting, JSON Unicode/null/nonfinite, TOML sai/thiếu trường,
logging directory/rotation/throttling, callback error, stop trước/giữa lượt,
collect đồng thời được serialize, deadline trễ được bỏ qua và không chạy dồn.

CLI được kiểm tra cả bốn chế độ với config tạm, --help, console entry point,
exit codes, JSON Lines, stdout tách logging, SIGINT và child-process cleanup.
Khởi tạo CPU baseline ở main thread rồi collect ở worker thread được xác minh.

## Lỗi đã phát hiện và sửa

| ID | Module | Lỗi và nguyên nhân | Sửa | Regression test | Kết quả |
|---|---|---|---|---|---|
| P02-01 | _support | `rate()` chỉ kiểm tra elapsed <= 0; NaN đi qua, Infinity tạo tốc độ 0 giả | Loại elapsed không hữu hạn, trả None | test_invalid_elapsed | PASS |
| P02-02 | config | Thiếu interval vẫn lấy default dù file config yêu cầu trường bắt buộc | Validate interval bắt buộc; constructor vẫn có default 1.0 | test_missing_interval_is_configuration_error | PASS |
| P02-03 | system | Boot time lỗi lần đầu bị cache None vĩnh viễn | Thử đọc lại boot time khi cache còn None | test_fallbacks | PASS |
| P02-04 | collector | Component trả None được gán trực tiếp, làm section JSON đổi kiểu | Kiểm tra kiểu section, giữ default model null fields và ghi collection_errors | test_component_none_keeps_section_schema | PASS |
| P02-05 | CLI | SIGINT bất đồng bộ giữa Condition.wait có thể giữ lock hoặc gây release unlocked lock; set trong except tiếp tục kẹt | Handler SIGINT chỉ gán cờ; Event subclass quan sát cờ sau wait, không khóa trong handler; bỏ set dư, khôi phục handler cũ khi thoát | test_sigint_does_not_reenter_interrupted_event, test_sigint_flag_does_not_acquire_event_lock, test_signal_handler_and_restoration, continuous subprocess | PASS |
| P02-06 | project | Ruff phát hiện type union dư, import/format, lambda capture, fallback sort và exception type | Sửa type/import/format, bind mountpoint, dùng min, TypeError cho cấu trúc config sai và CLI bắt lỗi tương ứng | Ruff + config/CLI tests | PASS |

Hai `noqa: BLE001` chỉ áp dụng tại ranh giới cô lập lỗi thành phần/process, có lý do
ngay trong mã. Không vô hiệu hóa rule toàn project, không loại dòng khỏi coverage.

Lượt regression đầu: 106 pass / 6 fail. Trong đó test CPU có expected tính sai
(40 busy ticks / 100 total ticks là 40%); sửa phép tính fixture sau khi đối chiếu
quy tắc không cộng guest hai lần, không thay đổi production CPU để ép test pass.

SIGINT đã tái hiện nhiều lần dưới coverage. Dùng sitecustomize trong subprocess
đăng ký faulthandler SIGUSR1; khi timeout 10 giây lấy stack trước khi kill/reap.
Stack ban đầu chỉ ra main kẹt trong threading.Event.set ở except KeyboardInterrupt,
dù run đã log dừng. Bỏ set dư thừa giải quyết đường kẹt này; kiểm thử lặp tiếp tục
phát hiện KeyboardInterrupt ngắt Condition._release_save rồi __exit__ phát sinh
`RuntimeError: release unlocked lock`. Không tăng timeout hoặc bỏ test.

Bản sửa cuối cài handler SIGINT chỉ gán boolean, không raise hay lấy lock.
_AgentStopEvent vẫn là threading.Event, nhưng wait/is_set cũng quan sát cờ này;
lượt wait/lấy mẫu hoàn tất rồi run dừng bình thường. Handler cũ được khôi phục
trong finally. Không tạo thread nền. Với interval mặc định, thời gian phản ứng khi
đang chờ tối đa khoảng một interval; lệnh psutil đang chạy không bị ngắt giữa chừng.

Regression tests kiểm tra không gọi Event.set sau interrupt, handler không lấy lock,
wait/is_set nhận cờ, handler cũ được khôi phục, cùng SIGINT thực ở cả hai chế độ.
Trước sửa, các lần chạy SIGINT riêng có thể pass nhưng full-suite lặp dưới coverage
vẫn tái hiện lỗi; lần sửa trung gian tái hiện ở lượt 16. Kết luận cuối dựa trên
stack, regression xác định và kiểm thử lặp của bản sửa cuối.

Sau bản sửa cuối: **20/20 full-suite runs dưới coverage đều pass**, tổng **2.480
test executions**, gồm **40 SIGINT subprocess cases**, thời gian **91.775 giây**.
Không còn timeout/deadlock hoặc lỗi release unlocked lock trong các lượt này.

Script đo runtime ban đầu có lỗi Counter nhận dictionary message thay vì keys;
đã sửa harness để đếm số snapshot lỗi và chạy lại đầy đủ. Không dùng số liệu của
lượt không tạo được báo cáo để kết luận benchmark.

## Kết quả cuối

| Nhóm | Total | Passed | Failed | Skipped |
|---|---:|---:|---:|---:|
| Environment Phase 01 | 7 | 7 | 0 | 0 |
| Unit Phase 02 | 110 | 110 | 0 | 0 |
| Integration hệ thống/CLI | 7 | 7 | 0 | 0 |
| **Tổng** | **124** | **124** | **0** | **0** |

`uv run pytest -v`: **124 passed**, 3.48 giây.
`uv run pytest --cov=network_monitor --cov-report=term-missing`: **124 passed**,
4.18 giây. Ruff check: All checks passed; Ruff format check: 36 files already formatted.
CLI với config/agent.toml xuất JSON hợp lệ, 310 process, collection_errors rỗng
trong lượt snapshot xác minh cuối. git diff --check không phát hiện lỗi whitespace.

## Coverage

Line coverage: **686/687 statements = 99.85%**, vượt mục tiêu 85%.
Báo cáo terminal pytest-cov hiển thị tổng 99% do cách làm tròn.

| Module | Coverage |
|---|---:|
| agent/__main__.py | 98.36% (60/61) |
| collector/_support.py | 100% |
| collector/collector.py | 100% |
| collector/cpu.py | 100% |
| collector/memory.py | 100% |
| collector/disk.py | 100% |
| collector/network.py | 100% |
| collector/process.py | 100% |
| collector/system.py | 100% |
| common/config.py | 100% |
| common/models.py | 100% |
| Package __init__ modules | 100% |

Dòng chưa được coverage trong process pytest là `raise SystemExit(main())` ở module
guard. Entry point thực tế được integration subprocess kiểm tra riêng. Đây là
line coverage, không tuyên bố exhaustive branch coverage hay mọi cấu hình Linux.

## Runtime 5 phút

Đo CLI thật, JSON mode, interval **1 giây**, DEBUG log vào file tạm. Hết thời gian,
gửi SIGINT và xác minh process đã được reap. Collection duration lấy từ DEBUG log,
độ phân giải 0.0001 giây; interval đo lúc parent nhận dòng JSON nên có jitter.
Một observer collector chạy song song để theo dõi baseline; cache đo là cache của
observer, không tuyên bố đọc được cache nội bộ của subprocess CLI.

| Chỉ số | Kết quả đo |
|---|---:|
| Thời gian | 300.0006 s |
| Snapshot nhận đủ dòng | 299 |
| Interval mean / min / max / P95 | 0.999938 / 0.896470 / 1.109520 / 1.031064 s |
| Collection mean / min / max / P95 | 0.112455 / 0.086700 / 0.203100 / 0.129400 s |
| Deadline bị bỏ qua | 0 |
| CPU CLI, 100% = một logical CPU | 11.597% |
| RSS min / max | 22,458,368 / 23,900,160 bytes |
| RSS đầu / cuối | 22,458,368 / 23,900,160 bytes |
| Threads min / max | 1 / 1 |
| JSON size min / mean / max | 91,210 / 92,146.0 / 93,726 bytes |
| Snapshot có collection_errors | 3 |
| Error category | process.exited |
| Warning log trong CLI | 2 |
| Observer baseline min / max | 306 / 315 |
| Observer baseline đầu / cuối | 311 / 310 |
| Exit SIGINT / child cleanup | Thành công |

Đây là số đo của phiên bản cuối có signal flag; các lượt 5 phút trước bản sửa
không được dùng thay thế cho bảng này.

299 snapshot là các dòng hoàn chỉnh trong cửa sổ 300 giây, với lần đầu chờ interval
và thời gian lấy mẫu; không đồng nghĩa bỏ deadline. CPU overhead gồm DEBUG logging
và serialize full process list; 11.6% một core tương ứng khoảng 1.45% tổng 8 logical
CPUs. RSS tăng khoảng 1.44 MB rồi nằm trong dải đo; 5 phút không chứng minh không
rò rỉ bộ nhớ trong mọi workload dài hạn. Không tăng thread theo số snapshot.
`process.exited` phản ánh process rời hệ thống trong khi lấy mẫu, không phải crash;
throttling đã hạn chế warning lặp.

Số liệu gốc: [phase-02-runtime.json](phase-02-runtime.json).

## Workload và đối chiếu hệ thống thật

- Worker dùng CPU khoảng 2 giây, cấp phát **16 MiB**. Quan sát process CPU peak
  **102.773%**, RSS peak **27,783,168 bytes**, per-core peak **100%**. Process
  xuất hiện, có baseline CPU, biến mất sau wait và baseline được dọn dẹp.
  RAM toàn hệ thống biến động đồng thời bởi các ứng dụng khác nên không suy diễn
  toàn bộ delta RAM là do worker. Tài nguyên của worker được giải phóng khi reap.
- File **8 MiB** ghi/fsync/đọc trong workspace, tự xóa bằng TemporaryDirectory.
  Counter write tăng **8,564,736 bytes** ở cả `nvme0n1` và `nvme0n1p2`; không cộng
  hai tầng này làm tổng. Delta có thể gồm metadata/hoạt động khác. Lượt đầu dùng
  /tmp không thấy block write (filesystem/cache); đã chạy lại trên workspace.
  Read có thể được phục vụ từ cache, không kết luận throughput đọc vật lý.
- Network workload thực không thực hiện: không có peer cục bộ được xác định cho
  interface không loopback. Không tạo traffic Internet, socket protocol hoặc đổi
  cấu hình mạng. Công thức và topology interface được kiểm tra bằng mock;
  discovery/counters thật được so với `ip addr` và `/proc/net/dev`.
- Hostname/kernel so với hostname/uname; physical/logical CPU so với lscpu;
  RAM/swap total so với /proc/meminfo và free; OS NAME so với /etc/os-release;
  disk total so với statvfs và df; uptime nằm giữa hai lần đọc /proc/uptime;
  load average so với /proc/loadavg; process hiện tại có trong full list.
  /proc/stat và /proc/diskstats đọc được; công thức CPU/disk được unit test bằng
  counter xác định. Không tuyên bố số đo biến động ở các thời điểm phải bằng nhau.

## Giới hạn và VM

- Chưa có quyền truy cập hợp lệ được cung cấp cho server-01/server-02; chưa chạy
  kiểm thử trên hai Ubuntu VM, không tìm credentials hoặc thiết lập SSH.
- IP NAT giống nhau được phép; chỉ `[agent].id` là định danh.
- Lưu lượng bridge/veth/tunnel có thể được tính ở nhiều interface; network totals
  là tổng interface không loopback, không phải throughput Internet duy nhất.
- Không chứng minh tải mạng thật, cold disk reads, soak test nhiều giờ/ngày hoặc
  hành vi mọi driver/VM. Interface/mount hotplug và counter reset dùng mock.
- Thông số không khả dụng vẫn là null; không yêu cầu quyền root để lấp dữ liệu.

Trên mỗi VM, cấu hình đúng ID/name rồi chạy:

```bash
uv sync
uv run python -m network_monitor.agent --config config/agent.toml --once --json
uv run pytest -v
uv run ruff check .
uv run ruff format --check .
uv run python scripts/validate_phase02.py --seconds 300 --output /tmp/nm-vm-runtime.json
```

Dùng `server-01` và `server-02` tương ứng, so sánh các nguồn /proc và kiểm tra Ctrl+C.
Chỉ đánh dấu Completed sau khi cả hai VM đã được xác minh.

## Lệnh tái hiện cục bộ

```bash
uv sync
uv run python --version
uv run python -c "import psutil; print(psutil.__version__)"
uv run python -c "import network_monitor"
uv run ruff check .
uv run ruff format --check .
uv run pytest -v
uv run pytest --cov=network_monitor --cov-report=term-missing
uv run python -m network_monitor.agent --config config/agent.toml --once --json
uv run python scripts/validate_phase02.py --seconds 300 --output /tmp/nm-runtime.json
```

Chạy từ repository root; script chỉ tạo process/file tạm có giới hạn và luôn dọn
chúng bằng finally/context manager. JSON measurements có thể khác ở mỗi lần chạy.

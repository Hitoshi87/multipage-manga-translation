# P1 — Báo cáo Triển khai & Benchmark Hiệu năng trên Mac mini M4

- **Mốc Git:** Commit local độc lập `P1` tại **`050c685ab8a86f3c3b651f2fe9c33590ae19936e`** (trên nền `H0` `a018489b184f3958621ac0a3e54fde8297cb715f`; chưa push remote). Rollback độc lập P1: `git revert 050c685ab8a86f3c3b651f2fe9c33590ae19936e`.
- **Môi trường đo:** Mac mini Apple M4 16 GB, Adobe Photoshop `26.11.7`, Python `3.12` (`.venv`), chạy hoàn toàn offline trên bản sao cô lập của The Chef Vol 35 (`005.jpg`, `006.jpg`, `008.jpg`, `014.jpg`, `021.jpg`).
- **Bảo toàn production & local edits:** Không sửa dữ liệu Vol 35; `prompts.py` (`11f5256f71...`) và `qa.py` (`e1c7d43e23...`) giữ nguyên; không gọi API tốn phí; không đổi backend MAGI, Clean Engine hay làm phẳng PDF.

## 1. Phạm vi triển khai P1 (Opt-in 100%)

| File | Thay đổi chính |
|---|---|
| `manga_ai/perf_trace.py` *(mới)* | Bộ ghi trace JSONL **opt-in** (`MMT_PERF_TRACE` hoặc `request.perf_trace`), đồng hồ đơn điệu `time.perf_counter()`, whitelist trường chặt (không bao giờ ghi thoại, OCR, ảnh, API key), đo RSS KiB / macOS `memory_pressure` / `vm.swapusage` / dung lượng đĩa trống và hàm `summarize_trace()` ghép chéo JSX ↔ Python theo `request_id`. |
| `manga_ai/magi_layout.py` | Tách rõ `process_cold_starts` khỏi `reloads_after_eviction`, đếm `evictions`, `cache_hits`, `cache_misses` trong `magi_stats()` và ghi `magi_model_load` / `magi_model_evict` / `magi_panels` khi bật trace; giữ nguyên contract `model.cache_info()` và `model.cache_clear()`. |
| `manga_ai/cli.py` | Trong `dispatch()`, đo tách `wait_ms` chờ `project_lock` khỏi `elapsed_ms` xử lý `backend_processing`, gắn `request_id`, `run_id`, `page_id`, `group_id`, cache stats và RSS khi bật trace. |
| `manga_ai/worker_daemon.py` | Ghi sự kiện `daemon_model_eviction` khi `release_models()` giải phóng cache và đo `wall_ms` / `elapsed_ms` / `overlap_ms` / join `wait_ms` trong `with_scan_ahead()` khi bật trace. |
| `scripts/core.jsxinc` | Thêm `MTA.perf` (thuần ES3, mặc định OFF), dùng bộ tích lũy `$.hiresTimer` đọc đúng 1 lần/gọi để giữ đơn điệu trong Photoshop; đo `rpc_request` (`wall_ms`, `wait_ms`, `poll_count`, `request_bytes`, `response_bytes`, gắn `request_id`), `snapshot`, và tách riêng `pdf_save_first` khỏi `pdf_save_retry` trong `saveAsWithTempFallback()`. |
| `Photoshop_Typeset.jsx` | Gắn span opt-in quanh `photoshop_open`, `photoshop_duplicate`, `overlay_creation`, `layout_dry_run`, `text_layer_creation`, `pdf_save_copy`, `sidecar`, `photoshop_close` mà không đổi `s.timings` hay checkpoint. |
| `tests/test_p1_perf_trace.py`, `tests/test_p1_jsx_perf.js` *(mới)* | Test mặc định OFF, lọc bảo mật, đồng hồ đơn điệu (kể cả hồi quy đọc đơn `$.hiresTimer`), MAGI cold-start vs reload sau eviction, ghép `request_id`, và tách `pdf_save_first` / `pdf_save_retry`. |

## 2. Kết quả kiểm thử (PASS 100%)

- **Toàn bộ hồi quy trước commit (PASS 100%):** **32/32** tệp JS test (`tests/test_*.js`) và **564/564** test Python (`unittest discover`).
- **Kiểm tra an toàn trước commit:** `$.hiresTimer` chỉ đọc duy nhất tại `scripts/core.jsxinc:175`; lỗi ghi trace không ném ngoại lệ làm hỏng workflow; 122 sự kiện trace thực sạch dữ liệu riêng tư; **pixel composite `005.pdf` OFF vs ON (2000×1388) có `max_abs_diff = 0`**.

## 3. Benchmark A/B — Overhead Timer OFF vs ON

### 3.1. Adobe Photoshop 26.11.7 (3 cặp đảo thứ tự sau warm-up, bản sao Vol 35 `005.jpg` + `008.jpg`)

| Cặp | Thứ tự | Timer OFF (ms) | Timer ON (ms) | Chênh lệch |
|---|---|---:|---:|---:|
| Pair 1 | `OFF → ON` | 27.182 | 26.284 | −898 ms (−3,30%) |
| Pair 2 | `ON → OFF` | 26.621 | 26.652 | +31 ms (+0,12%) |
| Pair 3 | `OFF → ON` | 26.328 | 26.635 | +307 ms (+1,17%) |
| **Tổng 3 cặp** | | **80.131** | **79.571** | **−560 ms (−0,70%, nằm trong dao động đo — không coi là tăng tốc)** |

- **Đối chiếu parity file PDF mở lại (`005.pdf`, OFF vs ON):** `layers_identical = true`, `sidecar_identical = true`, `7/7` layer văn bản giữ nguyên `LayerKind.TEXT` editable.

### 3.2. MAGI Python trên CPU (2 luồng, 5 snapshot Vol 35: `005`, `006`, `008`, `014`, `021`)

| Chỉ số | Timer OFF | Timer ON | Chênh lệch / Ghi chú |
|---|---:|---:|---|
| `process_cold_start` (tiến trình mới) | 11.873,07 ms | 7.636,92 ms | Gồm import PyTorch + Transformers + tải weights (chạy lần 2 được OS page cache). |
| `warm_total` (5 trang sau warm-up) | 1.837,32 ms | 1.849,75 ms | **+12,43 ms (+0,68%)** — đạt ngưỡng `< 2%`. |
| `magi_panels` warm mỗi trang | 364,0–369,6 ms | 368,4–372,4 ms | p50 = **370,6 ms/trang**, số panel khớp 100%. |
| `daemon_model_eviction` (`keep_stage='clean'`) | 70,89 ms | 89,85 ms | Evict thành công `manga_ai.magi_layout.model` (`evictions = 1`). |
| **`reload_after_eviction` (cùng tiến trình)** | **626,87 ms** | **673,88 ms** | **Chỉ ~0,63–0,67 giây** (khác hẳn 7,6–11,9 s khởi động tiến trình mới). |
| RSS sau cold / sau evict / sau reload | 1.002 / 1.587 / 1.725 MiB | 1.002 / 1.587 / 1.725 MiB | RSS tăng +384 KiB (+0,04%); `free_percent` 55–57%, `swap_used` giữ nguyên 2.005 MiB. |
| Bộ đếm cache MAGI | 1 cold, 1 reload, 7 hit, 2 miss | 1 cold, 1 reload, 7 hit, 2 miss | Phân tách chính xác cold-start vs reload sau eviction. |

## 4. Phân rã thời gian theo từng stage (Adobe Photoshop 26.11.7 + Python CLI)

Tổng hợp từ 8 lượt chạy có trace (`005` × 3, `008` × 3, `006` × 1, `014` × 1 — 104 sự kiện, 8/8 RPC ghép cặp `request_id` thành công, 0 lỗi):

| Stage | n | p50 (ms) | p95 (ms) | Min–Max (ms) | Ghi chú |
|---|---:|---:|---:|---:|---|
| **`text_layer_creation`** | 8 | **8.925,8** | **17.235,5** | 4.580,8 – 19.749,2 | **~1.250–1.650 ms mỗi bóng thoại** (probe + dàn + tạo layer native). |
| **`layout_dry_run`** *(chỉ đo khi chạy Pass 1 adaptive)* | 8 | **4.658,9** | **9.661,3** | 2.889,4 – 10.801,9 | ~650–980 ms/bóng; chú ý production Vol 35 dùng `uniform` nên bỏ qua Pass 1. |
| **`pdf_save_first`** (PDF giữ layer, 10,5–14,0 MiB) | 8 | **1.071,3** | **1.530,5** | 1.010,6 – 1.624,1 | 0 lỗi, 0 lần kích hoạt `pdf_save_retry`. |
| `snapshot` (duplicate + RGB 8-bit + PNG ~7,2–9,4 MiB) | 8 | 576,8 | 588,9 | 565,4 – 590,3 | Chi phí thực để tạo snapshot Photoshop cho `P7`. |
| `rpc_request` (tổng wall phía JSX) | 8 | 432,8 | 590,1 | 327,8 – 615,4 | Trong đó `backend_processing` p50 = **229,1 ms**, **bridge/polling overhead p50 = 203,7 ms** (p95 = 348,4 ms). |
| `overlay_creation` | 8 | 233,7 | 251,3 | 228,0 – 254,4 | 1 overlay RGBA toàn trang. |
| `photoshop_open` | 8 | 50,3 | 60,0 | 45,9 – 60,4 | Mở JPEG nguồn L 3000×4320. |
| `photoshop_close` | 16 | 15,2 | 26,4 | 6,7 – 32,2 | Đóng bản sao và bản nguồn. |
| `photoshop_duplicate` | 8 | 6,6 | 9,1 | 6,4 – 10,3 | Nhân bản tài liệu trong RAM. |
| `sidecar` (`.lettering.json`, 1,3–2,8 KiB) | 8 | 0,60 | 0,83 | 0,51 – 0,86 | Chi phí không đáng kể. |

### Chi tiết 4 trang đại diện (lượt trace cuối mỗi trang)

| Trang | Số bóng | Open | Snapshot | RPC wall | Overlay | Dry-run | Text layers | PDF save #1 | Retry | Sidecar | Close |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `008.jpg` | 3 | 49 ms | 579 ms | 503 ms | 254 ms | 2.960 ms | **4.581 ms** | 1.083 ms | 0 | 0,5 ms | 27 ms |
| `005.jpg` | 7 | 59 ms | 583 ms | 470 ms | 245 ms | 4.666 ms | **9.069 ms** | 1.018 ms | 0 | 0,6 ms | 33 ms |
| `006.jpg` | 10 | 46 ms | 565 ms | 396 ms | 228 ms | 7.543 ms | **12.567 ms** | 1.357 ms | 0 | 0,8 ms | 24 ms |
| `014.jpg` | 12 | 51 ms | 572 ms | 328 ms | 233 ms | 10.802 ms | **19.749 ms** | 1.624 ms | 0 | 0,9 ms | 29 ms |

## 5. Phân tích lỗi save trang `014.jpg`

- **Bằng chứng log production (`2846331`):** `draft_run` ghi lỗi `Could not complete the Save a Copy command because of a disk error (-1)` sau `photoshop_typeset_save = 22,544 s` (gồm dàn 12 bóng + save).
- **Kiểm tra tái lập trên bản sao cô lập (`014.jpg`, 12 bóng, Photoshop `26.11.7`, `ổ dữ liệu` trống `105,87 GiB`, `/tmp` trống `83,55 GiB`):**
  - **Chưa tái hiện được lỗi `disk error (-1)`.**
  - `pdf_save_first` hoàn tất ở lần thử đầu sau **1.624,1 ms** (`pdf_save_retry = 0`), xuất `10,64 MiB`, mở lại xác nhận đủ **12/12 layer `LayerKind.TEXT` editable**.
  - Ghi nhận đúng trạng thái **chưa tái hiện được**, không suy đoán nguyên nhân gốc.

## 6. Xếp hạng bottleneck thực tế theo mức ảnh hưởng (Vol 35+)

1. **Quét OCR + chờ API dịch tuần tự (`scan 413,8 s + baberu 87,4 s + draft/review 428,9 s` trên 27 trang production):** Vẫn là điểm nghẽn thời gian máy lớn nhất; P1 xác nhận chi phí tạo snapshot Photoshop chỉ **0,58 s/trang** — rất nhỏ so với 15–25 s scan+OCR, tạo dư địa rõ cho `P7`.
2. **`text_layer_creation` trong Photoshop (4,6–19,7 s/trang; ~1,25–1,65 s/bóng):** Chiếm **~77–86% thời gian dàn chữ + lưu** trong `uniform` mode (lớn gấp **8–12 lần** `pdf_save_first`!). Nguyên nhân đo được nằm ở số lần tạo/đo probe layer chữ trong Photoshop chứ **không phải** khâu ghi PDF. *(Đưa vào ứng viên tối ưu riêng sau P1 nếu cần; không sửa trong P1.)*
3. **Clean trên 8 trang nặng có cờ inpaint (141,6 s / 181,2 s clean production; 78,2%):** Chưa thay đổi; chờ `P5` truy nguyên route quầng/inpaint.
4. **Chi phí biên tập thủ công chưa đồng bộ ngược (861/1.032 lượt sửa Vol 31–33 chưa về project):** Là điểm nghẽn thời gian người dùng lớn nhất — giải trực tiếp bằng `P2` + `P4`.
5. **Lưu PDF giữ layer (`1,07 s` p50, `1,62 s` max trên 12 bóng) và MAGI reload sau eviction (`0,63–0,67 s`):** **KHÔNG phải bottleneck chính** như dự đoán trước P1. Việc giữ daemon sống (tránh cold-start tiến trình 7,6–11,9 s) quan trọng hơn nhiều so với giữ MAGI trong RAM khi clean (peak RSS sau reload đã 1,73 GiB).
6. **RPC file-polling bridge (`203,7 ms` p50/lượt):** Chỉ đáng chú ý nếu gọi nhiều RPC nhỏ lẻ; không phải ưu tiên hàng đầu.

## 7. Đề xuất ưu tiên giữa `P2`, `P3`, `P4`, `P5`, `P7` dựa trên bằng chứng P1

1. **`P2` (Ưu tiên #1 — tác động người dùng & mở khóa `P6-A/B/C`):** Giải quyết 861 lượt sửa chưa đồng bộ, tạo dữ liệu `human_approved` thật cho toàn bộ tuyến Story Memory `P6`.
2. **`P7` (Ưu tiên #2 — tác động tốc độ máy lớn nhất):** P1 vừa đo chi phí tạo snapshot Photoshop chỉ **0,58 s/trang** và MAGI reload cùng daemon chỉ **0,63–0,67 s** → điều kiện rất thuận lợi để benchmark scan-ahead 1 worker chồng lên thời gian chờ API (trần 146,7 s trên 5 cửa sổ).
3. **`P4` (Ưu tiên #3 — giảm chỉnh tay dàn chữ):** Giảm công sửa ngắt cụm tiếng Việt (`PHỤC / VỤ`) và đồng thời cung cấp số đo trên ≥100 bóng.
4. **`P5` (Ưu tiên #4 — chẩn đoán quầng clean):** Xác định rõ route sinh quầng trên `005 B006`, `021 B005`, `027 B004` trước khi cân nhắc `P9`.
5. **`P3` (Ưu tiên #5 — phạm vi hẹp):** Vì 3 ca manifest R03 đã đủ tiếng Nhật trong project thật, `P3` chỉ cần giữ phạm vi gọn cho ca thiếu thực sự, không ưu tiên trước `P2`/`P7`.

## 8. Nghiệm thu P1 & Rollback

| Tiêu chí | Kết quả |
|---|---|
| Timer opt-in, mặc định OFF không ảnh hưởng workflow | **ĐẠT** (test OFF + parity PDF/sidecar giống 100%). |
| Overhead timer `< 2%` (OFF vs ON, cùng điều kiện) | **ĐẠT** (Photoshop 3 cặp đảo thứ tự: **−0,70%**; MAGI warm: **+0,68%**). |
| Không regression nghiệp vụ, giữ nguyên native `LayerKind.TEXT` | **ĐẠT** (8 bộ JS + 26 test Python + mở lại PDF kiểm tra editable text). |
| Phân biệt cold-start vs warm-start & số lần MAGI reload | **ĐẠT** (cold 7,6–11,9 s vs reload sau eviction 0,63–0,67 s vs warm 0,37 s). |
| Tách layout khỏi save, tách save lần đầu khỏi retry | **ĐẠT** (`text_layer_creation` 8,9 s p50 vs `pdf_save_first` 1,07 s p50; `pdf_save_retry` kiểm bằng test lỗi & 0 retry trên bản sao). |
| Phân tích trang 014 không suy đoán | **ĐẠT** (ghi rõ chưa tái hiện được `disk error (-1)`, kèm số đo thực). |
| Không ghi dữ liệu riêng tư vào trace | **ĐẠT** (whitelist cứng + unit test Python & JSX). |

- **Rollback chỉ P1 (bảo toàn commit H0 `a018489` và 2 sửa local `prompts.py`/`qa.py`):**
  ```bash
  git checkout HEAD -- Photoshop_Typeset.jsx scripts/core.jsxinc manga_ai/magi_layout.py manga_ai/cli.py manga_ai/worker_daemon.py && rm -f manga_ai/perf_trace.py tests/test_p1_perf_trace.py tests/test_p1_jsx_perf.js docs/implementation/P1_PERFORMANCE_REPORT.md
  ```

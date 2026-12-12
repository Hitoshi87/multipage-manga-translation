# MMT V5 — Báo cáo triển khai & Benchmark P7 (Concurrent Scan-ahead từ Photoshop Snapshot)

- **Ngày thực hiện:** 2026-12-10
- **Commit local độc lập (P7):** `fcb45707276ee3696498708d4469308ef3a1580f` (`fcb4570`, chưa push remote; cha trực tiếp là P2-B `4f462b4`)
- **Phần cứng & phần mềm đo:** Mac mini M4 16 GB Unified Memory, macOS, Adobe Photoshop 2025 (`26.11.7`), Python 3.12 (`.venv`), MAGI chạy CPU, Baberu OCR local.
- **Chi phí API:** 0 request mạng / 0 API tốn phí (replay offline theo độ trễ đã ghi của Vol 35 `group_2a87dc4a`: `19,067 s`).
- **Trạng thái nghiệm thu:** **ĐÃ COMMIT LOCAL `fcb4570` — PASS WITH CONDITIONS** *(giữ `snapshotScanAhead` mặc định `false`, `max_items = 1`, `max_decoded_bytes = 128 MiB`; không mở rộng concurrency khi chưa có benchmark end-to-end toàn cửa sổ)*

---

## 1. Phạm vi thay đổi và thiết kế kỹ thuật (8 file, 0 đụng vào `prompts.py`/`qa.py`)

| File | Thay đổi chính |
|---|---|
| [manga_ai/input_memory.py](../../manga_ai/input_memory.py) | Bổ sung trường header-only `orientation` (EXIF 274) và `direct_jpeg` (`JPEG` + `RGB` + `orientation == 1`) trong `inspect_inputs()` (tương thích ngược 100%). |
| [manga_ai/volume_scan.py](../../manga_ai/volume_scan.py) | Thêm contract tường minh `input_kind='snapshot'`, `estimate_decoded_bytes()` (đọc header + IHDR trước khi giải mã), `can_scan_entry()`, `_snapshot_provenance()` (ghim `path`, `sha256` JPEG nguồn, `snapshot_sha256`, `size`, `source_size`, `orientation`, `color_mode`, `color_profile`, `settings_digest`, `ordinal`), `verify_snapshot()`, hỗ trợ `source_snapshot` tách biệt hoàn toàn với `source_jpeg` tại `stage()`, `publish()` (`snap_*`), và `existing_replies()`. **Tuyệt đối không gắn nhãn snapshot là `source_jpeg`.** |
| [manga_ai/worker_daemon.py](../../manga_ai/worker_daemon.py) | Nâng cấp `with_scan_ahead()` hỗ trợ cả `jpeg` lẫn `snapshot`, hàng đợi có chặn (`max_items = 1` mặc định cho snapshot, 1 worker nền), ngân sách byte **đã giải mã** (`DEFAULT_SCAN_AHEAD_BYTE_BUDGET = 128 MiB`), kiểm soát áp lực RAM (`pressure` file, `MAX_DAEMON_RSS_KIB`, `system_memory_tight(15)`), ghi trace P1 `scan_ahead_overlap` (kèm `bytes`, `overlap_ms`, `wait_ms`) và `scan_ahead_skipped`. |
| [manga_ai/translation/service.py](../../manga_ai/translation/service.py) | `export_mapping()` xuất cờ `source_snapshot: True` tách riêng khỏi `source_jpeg: True`. |
| [manga_ai/cli.py](../../manga_ai/cli.py) | Bổ sung RPC `translation_verify_snapshot` (gọi `volume_scan.verify_snapshot` dưới khóa project). |
| [Photoshop_Typeset.jsx](../../Photoshop_Typeset.jsx) | Bổ sung `buildScanAheadPlan()` (opt-in qua `cfg.snapshotScanAhead` hoặc `MTA.snapshotScanAheadEnabled`, mặc định **TẮT**), `cleanupAheadScratch()` trong `finally` (dọn scratch ngay cả khi HTTP 402/hủy), và gọi `translation_verify_snapshot` khi xuất trang có `source_snapshot`. Giữ nguyên đường JPEG RGB và checkpoint cũ. |
| [tests/test_p7_snapshot_scan_ahead.py](../../tests/test_p7_snapshot_scan_ahead.py) | 9 unit & failure-case test Python phủ toàn bộ ma trận lỗi P7. |
| [tests/test_p7_snapshot_jsx.js](../../tests/test_p7_snapshot_jsx.js) | 4 test Node VM kiểm tra `buildScanAheadPlan`, dọn scratch khi 402, ngưỡng byte budget, bỏ qua mở Photoshop cho RGB trực tiếp và `translation_verify_snapshot`. |

### Bảo toàn thay đổi local & dữ liệu production
- `manga_ai/translation/prompts.py`: giữ nguyên blob SHA `11f5256f71fbbcd7728ea76ab246c7ca464ac586`.
- `manga_ai/translation/qa.py`: giữ nguyên blob SHA `e1c7d43e2379c73a250f4a626244a35012c46a9e`.
- Production Vol 35 `project_e1732ead21249f9f.json`: SHA-256 trước và sau benchmark không đổi (`61215f69c767626f2934e375d3dec252e6677f7937498a83a2640b4c473908b2`). Toàn bộ benchmark chạy trên bản sao cô lập trong thư mục scratch riêng.

---

## 2. Kết quả kiểm thử (Unit + Regression + Failure-case)

| Bộ test | Kết quả | Ghi chú |
|---|---|---|
| `tests/test_p7_snapshot_scan_ahead.py` | **9/9 PASS** | Mixed L/RGB, EXIF=6 xoay & từ chối kích thước sai, sửa JPEG lúc worker đang stage → `publish` từ chối, snapshot PNG hỏng/thiếu, HTTP 402 abort, cancel giữa chừng, pressure file / system RAM tight / vượt byte budget trước giải mã, resume giữ nguyên sửa tay OCR, trace `scan_ahead_overlap`, không gắn nhãn `source_jpeg`. |
| `tests/test_p7_snapshot_jsx.js` | **4/4 PASS** | Bounded `max_items=1`, cleanup scratch khi 402, vượt byte budget không mở Photoshop, RGB trực tiếp không mở Photoshop, `translation_verify_snapshot`. |
| Toàn bộ JS test suite (`tests/test_*.js`) | **34/34 PASS** | Gồm `test_volume_timings.js`, `test_resume_checkpoint.js`, `test_save_integrity.js`, `test_h0_review_intent.js`, `test_p1_jsx_perf.js`, `test_p2b_feedback_ui.js`. |
| Toàn bộ Python test suite (`unittest discover`) | **582/582 PASS** (`7,63 s`) | Không có regression trên bất kỳ module nào. |

---

## 3. Kết quả Benchmark A/B trên bản sao cô lập Vol 35 (Mac mini M4 16 GB)

### Thiết kế phép đo
- **Trang thử thật (bản sao cô lập):** `007.jpg` (mode `L`, `3000×4320`, 9 bóng thoại Vol 35 thật — dùng cho nhóm dịch Window 1 & xuất PDF editable bằng Adobe Photoshop 26.11.7) và `008.jpg` (mode `L`, `3000×4320`, 3 bóng thoại — trang kế tiếp đầu Window 2).
- **Ước lượng bộ nhớ giải mã 1 trang:** `3000 × 4320 × 4 = 51.840.000 byte` (`≈ 49,4 MiB`), nằm gọn dưới ngưỡng mặc định `128 MiB` (`max_items = 1`).
- **Độ trễ API offline replay:** `19,067 s` (`group_size = 35`), khớp chính xác `group_2a87dc4a` của Vol 35 (`9,691 s` draft + `9,376 s` review).
- **Cấu hình thực thi:**
  - **Biến thể A (Tuần tự, P7 OFF):** Dịch Window 1 (`19,067 s`) → Xuất PDF editable `007.jpg` trong Photoshop thật → Quét tuần tự `008.jpg` (Photoshop mở + `MTA.snapshot` + `analyse(ai+magi)` + `index_page` + `baberu_ocr`).
  - **Biến thể B (P7 Snapshot Scan-ahead, `max_items = 1`, `max_decoded_bytes = 128 MiB`):** Photoshop mở `008.jpg` + `MTA.snapshot` vào scratch + đóng → Chạy `translation_autopilot` (`19,067 s`) chồng lấp với worker `volume_scan.stage` (`analyse(ai+magi)` + `baberu_ocr`) rồi join + `publish` dưới `project_lock` → Xuất PDF editable `007.jpg` trong Photoshop thật → Đầu Window 2 tái sử dụng `008.jpg` qua `scan_and_ocr_batch` (`existing_replies`) + kiểm tra `translation_verify_snapshot`.
- **Thứ tự đảo chiều:** 1 cặp warm-up (tách riêng cold-start) + **3 cặp warm đối xứng** (`A1→B1`, `B2→A2`, `A3→B3`).

### Bảng số đo chi tiết từng lượt

| Lượt | Biến thể | Tổng Wall (s) | Tạo Snapshot (s) | Dịch + Join (s) | Overlap (s) | Join Wait (ms) | Export 007 PDF (s) | Window 2 `008.jpg` (s) | Python RSS (MiB) | PS RSS (MiB) | Free Mem (%) | Swap Used (MB) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Warm-up (cold) | A | 47,99 | 0,00 | 19,12 | 0,00 | 0,00 | 3,60 | 25,27 | 1.639 | 1.229 | 48,0 | 1.773,0 |
| Warm-up (warm1) | B | 24,11 | 0,98 | 19,32 | 4,22 | 0,03 | 3,75 | 0,05 | 1.941 | 1.235 | 44,0 | 1.773,0 |
| **Pair 1** | **A** | **26,37** | 0,00 | 19,14 | 0,00 | 0,00 | 3,77 | 3,46 | 1.983 | 1.391 | 46,0 | 1.773,0 |
| **Pair 1** | **B** | **24,01** | 0,93 | 19,36 | 4,21 | 0,02 | 3,66 | 0,06 | 1.270 | 1.444 | 47,0 | 1.773,0 |
| **Pair 2** | **B** | **23,93** | 0,90 | 19,29 | 3,00 | 0,01 | 3,68 | 0,05 | 1.030 | 1.493 | 50,0 | 1.773,0 |
| **Pair 2** | **A** | **26,35** | 0,00 | 19,15 | 0,00 | 0,00 | 3,65 | 3,55 | 1.874 | 1.221 | 45,0 | 1.773,0 |
| **Pair 3** | **A** | **26,46** | 0,00 | 19,15 | 0,00 | 0,00 | 3,79 | 3,51 | 1.735 | 1.122 | 45,0 | 1.773,0 |
| **Pair 3** | **B** | **24,24** | 1,03 | 19,35 | 4,23 | 0,02 | 3,81 | 0,05 | 1.781 | 1.411 | 45,0 | 1.773,0 |

### Tổng hợp Warm A/B (`n = 3` cặp sau warm-up)

| Chỉ số | Tuần tự (A) | Snapshot Prefetch (B) | Chênh lệch | Tiêu chí P7 | Đánh giá |
|---|---:|---:|---:|---|---|
| **Tổng wall time (p50)** | **26,37 s** *(26,35–26,46)* | **24,01 s** *(23,93–24,24)* | **−2,37 s (−8,97%)** | Giảm ≥ 5% | **ĐẠT ở lát cắt ranh giới** *(không diễn giải thành cải thiện toàn pipeline)* |
| **Export PDF p50 / p95 *(sơ bộ, n = 3)*** | 3,77 s / **3,79 s** *(sơ bộ)* | 3,68 s / **3,81 s** *(sơ bộ)* | **+0,31%** ở p95 *(sơ bộ, n = 3)* | Tăng tối đa ≤ 5% | **ĐẠT sơ bộ** *(n = 3 chưa đủ độ tin cậy thống kê cho p95)* |
| **Chi phí tạo snapshot Photoshop** | 0,00 s | **0,93 s** *(0,90–1,03)* | +0,93 s | Phải tính vào tổng wall | Đã cộng đầy đủ vào tổng wall B |
| **Thời gian chồng lấp / Join wait** | 0,00 s / 0,00 ms | **4,21 s** / **0,02 ms** | 100% nằm gọn trong chờ API | Join sạch, không nghẽn | **ĐẠT** |
| **Đầu Window 2 (`008.jpg`)** | **3,51 s** | **0,054 s** | −3,46 s (−98,5%) | Tái dùng không quét lại | **ĐẠT** |
| **Swap (`vm.swapusage` used)** | 1.773,0 MB | 1.773,0 MB | **0,0 MB** | Không tăng swap kéo dài | **ĐẠT** |
| **Free memory (`memory_pressure`)** | 45%–46% | 45%–50% | Ổn định | Không tụt áp lực RAM | **ĐẠT** |
| **Toàn vẹn parity (pixel/OCR/payload/ordinal)** | Chuẩn đối chứng | `max_abs_diff = 0`, 100% khớp | **0 sai lệch** | Trùng tuyệt đối với A | **ĐẠT** |

### Kiểm chứng Parity (7/7 PASS)
- `pixel_shape_match`: `true` (`(4320, 3000, 3)`)
- `pixel_max_abs_diff`: **`0`** (từng pixel `original.png` giữa A và B giống nhau tuyệt đối)
- `payload_identical`: `true` (cùng `segment_id`, `page_id`, thứ tự gửi vào provider)
- `ordinal_identical`: `true` (`9`)
- `regions_identical`: `true` (3 vùng `B001`, `B002`, `B003` cùng tọa độ hộp)
- `ocr_identical`: `true` (cả 3 chuỗi Baberu tiếng Nhật trùng từng ký tự)
- `b_never_labeled_source_jpeg`: `true` (`source_snapshot` có mặt, `source_jpeg` vắng mặt)

---

## 4. Giới hạn phép đo & Lý do giữ Opt-in (chưa bật mặc định)

1. **Không diễn giải mức giảm 8,97% tại ranh giới cửa sổ thành cải thiện toàn pipeline:** Trên lát cắt ranh giới đo thực tế (1 nhóm dịch `19,07 s` + 1 trang export + 1 trang quét `008.jpg`), P7 giảm **−8,97% (`−2,37 s`)**. Tuy nhiên, trên toàn bộ cửa sổ 4 trang Vol 35 (~`210 s` gồm 4 scan, 2 nhóm dịch, 4 clean, 4 dàn chữ đầy đủ `MTA.addBubbleText` + lưu PDF), mức tiết kiệm với `max_items = 1` trên một trang nhẹ (3 bóng, warm `3,51 s`) ước tính chỉ khoảng **~1,1%**, và lên đến **~5%–7%** khi trang kế tiếp nhiều bóng/phải nạp lại model scan sau bước Clean (như lượt thực tế Vol 35 `008.jpg` tốn `17,18 s` hoặc cold-start `25,27 s`).
2. **Số liệu `p95` với `n = 3` chỉ là số liệu sơ bộ, chưa đủ độ tin cậy thống kê:** Giá trị `export p95` (`3,79 s` vs `3,81 s`, `+0,31%`) được tính trên 3 cặp đo warm (`n = 3`), thực chất tương đương giá trị lớn nhất trong mẫu 3 lượt. Cần mẫu lớn hơn trên chạy end-to-end nhiều cửa sổ trước khi đưa ra kết luận thống kê về đuôi phân bố (`p95`).
3. **Chi phí `osascript` trong harness:** Trong harness Python, `ps_make_snapshot` gồm thêm ~`0,35 s` overhead gọi `osascript` mỗi lần (`0,93 s` tổng so với `~0,58 s` nội bộ `MTA.snapshot` đo ở P1). Trong phiên Photoshop chạy trực tiếp `Photoshop_Typeset.jsx`, chi phí tạo snapshot thực tế sẽ thấp hơn thêm ~`0,35 s/trang`.
4. **Export trong benchmark rút gọn ở tạo text layer đơn giản:** Harness đo `export_ms` tạo 9 native `LayerKind.TEXT` + `PDFSaveOptions(preserveEditing=true)` (`~3,8 s`) thay vì toàn bộ `MTA.addBubbleText` + clean (`~10–15 s`).

**Quyết định giữ cấu hình an toàn:** Giữ `snapshotScanAhead` mặc định **`false`**, `max_items = 1`, `max_decoded_bytes = 128 MiB`, và **không mở rộng concurrency** khi chưa có benchmark end-to-end toàn pipeline.

---

## 5. Phương án Rollback độc lập (chỉ hoàn tác P7)

- **Tắt nhanh tại runtime:** Không cần sửa code — cờ mặc định đã là `false` (`snapshotScanAhead` tắt); giữ nguyên hoặc đặt `MTA.snapshotScanAheadEnabled = false` sẽ quay 100% về luồng quét tuần tự Photoshop và checkpoint cũ.
- **Hoàn tác commit local độc lập P7 (bảo toàn tuyệt đối `H0`, `P1`, `P2-A`, `P2-B`, `prompts.py` và `qa.py`):**
  ```bash
  git revert fcb45707276ee3696498708d4469308ef3a1580f
  ```
  *(Tuyệt đối không dùng `git reset --hard` hay `git checkout -- .` để tránh ảnh hưởng các sửa local không liên quan.)*

# Kế hoạch tối ưu tốc độ MMT V2 (Bản gộp số đo thực tế + audit mã nguồn)

> Hợp nhất số đo log thật Vol 31–34 (6h11 Vol 32, 5h05 Vol 34) + benchmark 1 trang `3000×4320` trên máy Apple Silicon **10 nhân / 16 GiB RAM**.
> **Nguyên tắc bất di bất dịch:** giữ nguyên chất lượng dịch (kèm lượt rà tích hợp), giữ nguyên chất lượng clean (`art_draft`), và **giữ nguyên xuất PDF có layer** (vì cả khâu dàn chữ + lưu PDF chỉ tốn ~30 phút/180 trang, không phải nút thắt lớn nhất).

---

## 1. Phân bổ thực tế 6 giờ 11 phút / Vol (180 trang)

| Khâu | Thời gian hiện tại | Nguyên nhân gốc xác minh trong code |
|---|---:|---|
| **1. Dịch nháp + Rà tích hợp (API)** | **~131 phút** (Vol 32: 69p + 62p, 87 nhóm) | `batchSize=2` băm nhỏ thành 87–90 nhóm (~10 bóng/nhóm), chạy tuần tự 100%. |
| **2. Scan + OCR + MAGI + Visual OCR API** | **~55 – 70 phút** | Scan/MAGI chạy CPU (`38–44p`); `engine.py` gọi thừa **15 subprocess Tesseract/trang (`2,71s`)** dù Baberu ghi đè; `visual_ocr` API dính **85 lỗi (12p chết)** ở Vol 34; `baberu_ocr.py` hardcode 2 luồng + re-hash SHA-256 90 lần. |
| **3. Clean AI (`art_draft` + `CTD` + `LaMa`)** | **~45 – 60 phút** | `detailed_mask()` chạy `ctd_mask(1024×1024)` thừa cho **tất cả 10–15 vùng trên trang** thay vì chỉ vùng `selected` (`19,65s/trang` dù `LaMa` chỉ mất `1,69s`); `hardware.py` bóp 2 luồng + tắt memory arena; `worker_daemon.py` xả `LaMa` (**8s load**) ngay sau **mỗi 1 trang clean**. |
| **4. 91 lần restart Photoshop + mở trang 2 lần** | **~25 – 35 phút** | Vol 32 chạy **91 lượt Photoshop** (~16p chuyển lượt) dù đỉnh RAM mới `3,24 / 5,6 GiB`; mở mỗi JPG 2 lần (lần 1 chỉ để `snapshot()` PNG). |
| **5. Dàn chữ + Lưu PDF giữ layer** | **~30 phút** (Vol 34: overlay → PDF) | Đã đo thật trên 180 trang; còn tối ưu thêm được bằng giảm lặp `placedLinesFit()` trong `core.jsxinc`. |

---

## 2. 5 gói công việc theo thứ tự ưu tiên (làm ĐÚNG 1 gói mỗi lượt)

Mọi gói đều giữ nguyên hợp đồng dữ liệu và phải chạy PASS toàn bộ test liên quan trước khi commit:
```bash
.venv/bin/python -m unittest discover -s tests -p "test_*translation*.py"
.venv/bin/python -m unittest tests.test_cast tests.test_photoshop_supervisor
```

### SP0 · Đo thời gian từng khâu + Dừng chờ đúng cách khi gặp HTTP 402 (0,5 ngày)
**Mục tiêu:** có bảng đo thời gian tách bạch từng khâu và hết cảnh 80+ lượt lỗi 402 chạy tiếp vô ích.
1. Ghi timing chi tiết theo từng trang/nhóm (giây của `scan`, `baberu`, `visual_ocr`, `draft`, `review`, `shorten`, `clean`, `photoshop_typeset_save`, `ps_recycle`) vào log chạy (`draft_*.json` / `supervisor_status.json`) mà không phá schema cũ (chỉ thêm trường optional `timings`).
2. Trong `manga_ai/translation/autopilot.py` (khoảng dòng 15–30) và `manga_ai/photoshop_supervisor.py`: phân loại **HTTP 402 (Payment Required)** là lỗi hệ thống (`systemic`) giống 401/403 để **dừng ngay tại checkpoint và chuyển supervisor sang trạng thái chờ (`waiting_auth` / chờ nạp token)** thay vì để hàng chục nhóm tiếp theo tiếp tục bắn API lỗi.
3. Viết unit test xác nhận: gặp 402 dừng ngay sau 1 nhóm, giữ nguyên checkpoint và không đếm vào `failed_attempts` vĩnh viễn.

### SP1 · Vá điểm nghẽn nóng trong Python AI (`art_draft`, đa luồng ONNX, giữ LaMa, bỏ Tesseract thừa) (0,5 – 1 ngày)
**Mục tiêu:** cắt ~50–70 phút xử lý nội bộ trên máy mà **không đổi 1 pixel chất lượng clean/OCR**.
1. `manga_ai/model_preview.py` (`detailed_mask`) + `manga_ai/engine_art_draft.py`: truyền danh sách `target_boxes` (chỉ các vùng trong `selected`) vào `detailed_mask`, **chỉ chạy local `ctd_mask(crop)` cho những detection giao với `selected`** thay vì toàn bộ 10–15 vùng trên trang.
2. `manga_ai/hardware.py` (`configure_low_memory_session_options`) và `manga_ai/baberu_ocr.py`:
   - Trên máy ≥ 16 GiB có ≥ 8 nhân CPU, nâng `intra_op_num_threads = min(6, max(2, (os.cpu_count() or 4) - 2))` và **bật lại `enable_cpu_mem_arena = True`, `enable_mem_pattern = True`** (vẫn giữ tách pha Scan vs Clean nên không chồng RAM).
   - Cache kiểm tra SHA-256 của 3 file model Baberu theo `(path, size, mtime_ns)` trong tiến trình.
3. `manga_ai/worker_daemon.py` (`after_dispatch`, khoảng dòng 190): **bỏ xả `HEAVY_INPAINT_CACHES` (`lama_session`) ngay sau mỗi 1 trang clean** — chỉ xả LaMa khi chuyển pha `clean → scan`, hoặc khi `current_rss_kib() >= 2.2 GiB` / `system_free_percent() < 20%`.
4. `manga_ai/engine.py` (`analyse`, khoảng dòng 552): thêm tham số optional `skip_tesseract=False`; khi pipeline tự động dùng **Baberu OCR** (`translation_auto_ocr_page`) thì truyền `skip_tesseract=True` để bỏ 15 subprocess Tesseract thừa (`2,71s/trang`) trong khi vẫn giữ nguyên toàn bộ tạo vùng, `safe_rectangle`, và `panel_order`.
5. `scripts/core.jsxinc` (khoảng dòng 191): nâng `OMP_THREAD_LIMIT` và `OPENBLAS_NUM_THREADS` từ `1` lên `4` (hoặc cấu hình động theo số nhân CPU).
6. Nghiệm thu: unit test đầy đủ + chạy đo benchmark offline trên 1 trang thật (`Vol 34 / 005.jpg`), xác nhận `clean(art_draft)` giảm từ ~`19,6s` xuống `< 6s` và `analyse` bỏ Tesseract nhanh hơn rõ rệt.

### SP2 · Gom 4 trang dịch + Giảm restart Photoshop + `visual_ocr` chọn lọc (1 ngày)
**Mục tiêu:** giảm **28% lượt API** (`87 → 63 nhóm`), giảm **~70% số lần restart Photoshop** (`91 → ~25–30 lượt`), và chặn lỗi JSON ở `visual_ocr`.
1. **Tách cửa sổ gom thoại dịch (4 trang/nhóm)** khỏi giới hạn batch mở Photoshop:
   - Giữ nguyên `group_size = 20`, tăng cửa sổ chuẩn bị/gom nhóm streaming từ `2` lên **`4` trang** (`manga_ai/translation/service.py`, `Photoshop_Typeset.jsx`) trong khi vẫn giữ checkpoint xuất từng trang PDF.
2. **Nâng chu kỳ restart Photoshop trên máy 16 GiB:**
   - Số đo thật Vol 32 cho thấy đỉnh RAM Photoshop chỉ đạt `3,24 GiB` so với ngưỡng `5,6 GiB`. Cho phép `batch_size = 4` (tự động hạ xuống `2` chỉ khi `peak_rss >= 4,5 GiB` hoặc `system_free_percent < 25%`) và giữ cơ chế `pressureFile` dừng an toàn khi RAM tăng.
3. **`visual_ocr` chọn lọc & tắt `thinking` cho bước phụ:**
   - Trong `manga_ai/translation/service.py` (`translation_visual_ocr_page` / `shorten.py`): chỉ gọi `visual_ocr` cho bóng có **số liệu, tên riêng/furigana mờ, hoặc OCR bất đồng/rỗng**; gộp crop từ nhiều bóng trong 1 lượt trong giới hạn ảnh; đặt `thinking='off'` (hoặc tắt reasoning sâu) cho `visual_ocr` và `auto_shorten` để giảm độ trễ và giảm lỗi JSON.
4. Nghiệm thu: unit test cho gom 4 trang, hạ batch động khi chạm RAM, và lọc `visual_ocr`; mô phỏng trên Vol 32 xác nhận số nhóm giảm về ~63.

### SP3 · Python scan thẳng từ JPG gốc + Gối đầu chuẩn bị trang kế tiếp trong lúc chờ API (1,5 ngày)
**Mục tiêu:** bỏ hoàn toàn việc Photoshop mở mỗi trang lần 1 chỉ để `snapshot()` PNG, và lồng thời gian Scan/OCR trang kế tiếp vào thời gian chờ mạng của API.
1. Khi chạy từ thư mục ảnh (`srcFolder != null`), thêm RPC `scan_and_ocr_batch` trong `worker_daemon.py` để Python đọc thẳng file JPG trên đĩa (kiểm tra kích thước + tạo `original.png` bằng Pillow/OpenCV), chạy `analyse(skip_tesseract=True)` + `translation_index` + `baberu_ocr` mà **không mở Photoshop**. Photoshop chỉ mở mỗi trang **đúng 1 lần** ở bước đặt overlay + dàn chữ + xuất PDF.
2. Cho phép **1 worker local chuẩn bị trước tối đa 1 nhóm (4 trang) tiếp theo** (Scan + Baberu OCR) trong lúc nhóm hiện tại đang gọi API dịch, trong khi phần dịch vẫn **commit nghiêm ngặt theo đúng thứ tự đọc** để bảo toàn 100% `dialogue_memory`, tên riêng và xưng hô.
3. Nghiệm thu: unit test đảm bảo không race condition trên `project_lock`, thứ tự commit bất biến, và hủy (`cancel`) dừng sạch cả worker chuẩn bị trước.

### SP4 (Tùy chọn — chỉ làm sau khi đo thực tế SP0–SP3)
- Tối ưu `placedLinesFit()` lặp thừa trong `scripts/core.jsxinc` (`addText()`, dòng 596) + dùng `PurgeTarget.HISTORYCACHES`/`CLIPBOARDCACHE` thay `ALLCACHES` sau mỗi trang.
- Chạy song song API theo **Menu độc lập** (`concurrency=2–3`) cho các bộ truyện chia chương/Menu độc lập như *The Chef*.

---

## 3. Mục tiêu tốc độ dự kiến (1 Vol 180 trang, vẫn giữ 100% chất lượng & PDF giữ layer)

- **Hiện tại:** **~5,5 – 6,5 tiếng** (Vol 32: 6h11, Vol 34: 5h05).
- **Sau SP0 + SP1 + SP2:** **~2,8 – 3,5 tiếng** (giảm gần một nửa, rủi ro cực thấp).
- **Sau SP3 (+ SP4 nếu cần):** **~1,5 – 2,2 tiếng** (nhanh gấp **3× – 4×**, vẫn giữ nguyên chất lượng dịch và PDF giữ layer).

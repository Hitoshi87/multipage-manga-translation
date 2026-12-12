# P2 — Báo cáo Triển khai P2-A (Backend), P2-B (Editor Integration) & P2 Pilot

- **Mốc Git:**
  - `H0` commit local: `a018489b184f3958621ac0a3e54fde8297cb715f`
  - `P1` commit local: `050c685ab8a86f3c3b651f2fe9c33590ae19936e`
  - **`P2-A` (Backend) commit local:** **`c565336fbb067bfcbf2c9555432d4031130a4124`** (chỉ 3 file `manga_ai/feedback_importer.py`, `manga_ai/cli.py`, `tests/test_p2_feedback_importer.py`; chưa push remote). Rollback độc lập P2-A: `git revert c565336fbb067bfcbf2c9555432d4031130a4124`.
  - **`P2-B` (Editor Integration + UI `1107-ui.7`) commit local:** **`4f462b40e8accdfef2961900fa54678fed7cd47e`** (chỉ 3 file `Photoshop_Typeset.jsx`, `scripts/core.jsxinc`, `tests/test_p2b_feedback_ui.js`; chưa push remote). Rollback độc lập P2-B: `git revert 4f462b40e8accdfef2961900fa54678fed7cd47e`.
- **Bảo toàn production & local edits:** Toàn bộ dry-run, smoke và gói pilot chạy trên bản sao cô lập Vol 31–33 (SHA-256 3 project production trước = sau, 0 byte thay đổi); `prompts.py` (`11f5256f71...`) và `qa.py` (`e1c7d43e23...`) giữ nguyên; không triển khai SQLite/Story Memory/RAG hay gọi API tốn phí.

## 1. P2-A — Backend (ĐÃ COMMIT LOCAL `c565336` — PASS)

- **Module & RPC:** `manga_ai/feedback_importer.py` + 3 RPC trong `manga_ai/cli.py` (`feedback_discover`, `feedback_apply_decision`, `feedback_reconcile`), tất cả đi qua `_dispatch_with_project_lock`.
- **Gia cố backend trước commit P2-A:**
  - `make_decision_id()` sinh `decision_id` xác định theo `(candidate_id, intent, reviewer, source_revision, text)` để mọi lượt retry tự động idempotent.
  - **Không tin dữ liệu client mù quáng:** `apply_decision()` yêu cầu `expected_source_revision` không rỗng cho `approve_semantic`/`approve_lettering`, chặn bypass `None == None` trên legacy segment thiếu `source_revision`/`manifest`/`region_id`, từ chối mọi ứng viên mang xung đột không thể duyệt (`ambiguous_metadata`, `layer_mismatch`, `deletion`, `missing_result`).
  - **Ép held-out ở phía backend:** tự đọc `tools/eval_pages.json` phía server và ghi `held_out` / `corpus_eligible = False` vào `feedback_decisions[decision_id]`, bỏ qua mọi giá trị giả mạo từ client.
- **Khám phá chỉ đọc (`discover_job_candidates`, `discover_sidecar_candidates`):** giữ nguyên contract đọc read-only, 3 ý định tường minh (`record_only`, `approve_semantic`, `approve_lettering`), khóa lạc quan và biên nhận pending + `reconcile_receipts`.

## 1b. P2-B — Editor Integration trong Photoshop (chưa commit — PASS WITH CONDITIONS)

- **Kiểm tra ban đầu:** 3 RPC `feedback_discover`, `feedback_apply_decision`, `feedback_reconcile` trước P2-B chưa được nối với giao diện editor.
- **Tích hợp tối thiểu vào `Photoshop_Typeset.jsx` (thuần ES3, không viết app mới):**
  - Thêm hộp thoại `openFeedbackImporter` và nút **`Nhập sửa tay…`** ngay trong *Rà soát nhanh* (`openReview`) và panel *Dịch AI / project* (`translationSetup`).
  - Đủ thành phần yêu cầu: bộ lọc `Tất cả / Candidate / Conflict`, danh sách candidate & conflict, dòng metadata (`Vol | Trang | Vùng | Segment | Run`), ảnh crop tiếng Nhật qua RPC `translation_ocr_crop` sẵn có + nút `Mở vùng nguồn trong Photoshop` (`reviewFocus`), ô chỉ đọc bản dịch hiện tại, ô bản dịch sau sửa Photoshop, ô bằng chứng & trạng thái revision/held-out, ô lý do xung đột, 4 nút tường minh (`Chỉ ghi nhận`, `Duyệt nghĩa`, `Duyệt lettering`, `Bỏ qua`), điều hướng `← Câu trước` / `Câu tiếp →`, nút `Đối soát biên nhận (Reconcile)` và dòng trạng thái ghi thành công / cần reconcile.
  - Khóa nút `Duyệt nghĩa` / `Duyệt lettering` trên các xung đột không thể duyệt (`deletion`, `ambiguous_metadata`, `missing_result`, `layer_mismatch`), không suy ý định từ văn bản giống nhau, giữ nguyên contract `H0`.
- **Lỗi thật bắt được & đã vá nhờ smoke Photoshop 26.11.7:** ExtendScript ES3 không có `Array.prototype.indexOf` — đã thay bằng `listIndex(arr, val)` thuần ES3.
- **Bằng chứng Native Photoshop 26.11.7 (`p2b_native_report.json` — 7/7 bước PASS trên bản sao `pilot_batch_25.json`):**
  1. Tải đủ 25 ứng viên pilot qua `feedback_discover` thật, hiển thị đúng JP/bản dịch/revision và nạp ảnh crop tiếng Nhật (`crop_loaded = true`).
  2. Bấm `Mở vùng nguồn trong Photoshop` mở đúng bản sao `vol31_005_005.pdf` và chọn trúng layer `B005`.
  3. Bấm `Chỉ ghi nhận` (`005 B005`) → ghi `feedback_decisions` (`dec_185307df...`), **0 thay đổi** trên result row.
  4. Bấm `Duyệt lettering` (`005 B003`) → `lettering_status='human_approved'`, giữ nguyên `status='needs_review'` và `history_len=0`.
  5. Bấm `Duyệt nghĩa` (`006 B006`) rồi bấm lại lần 2 → lần 1 ghi `human_approved` + `history_len=1`, lần 2 nhận diện **idempotent, 0 history thừa**.
  6. Chuyển sang xung đột `deletion` (`Vol 33 · 011 · B003`) → cả hai nút duyệt đều bị khóa (`enabled = false`).
  7. Mô phỏng biên nhận pending sau crash và bấm `Đối soát biên nhận (Reconcile)` → `feedback_reconcile` khớp sạch `1/1`, `history_len` vẫn `1`.
  8. 3 project production Vol 31–33 có SHA-256 trước = sau (`0` byte đổi); Photoshop đóng sạch (`0` tài liệu mở).
- **Tinh chỉnh đọc/biên tập (`1107-ui.7`):**
  - Tăng độ tương phản chữ sáng trên nền tối cho các ô chỉ đọc (`jpBox`, `currentBox`, `evidenceBox`) bằng `applyTextStyle` + khóa nội dung qua `lockEditText` thay vì cờ `readonly` bị mờ xám trên macOS Dark Mode.
  - Phóng lớn khung ảnh crop tiếng Nhật (`350×210`, vùng ảnh `330×185`) và scale giữ nguyên tỷ lệ khung hình theo `img.size`.
  - Thu gọn danh sách bên trái xuống `275 px` (~28% bề rộng, cao `560 px`) và mở rộng cột phải lên `680 px`, tăng cỡ chữ `14 pt` cho hai ô bản dịch trước/sau.
  - Bổ sung thanh highlight khác biệt theo từ (`Thay đổi: [− ...] → [+ ...]`, cập nhật tức thời khi sửa), panel `▸ Thông tin kỹ thuật (revision / hash)` đóng/mở được (mặc định thu gọn), thanh `progressbar` tiến độ và dòng giải thích ngắn chức năng 4 nút.
  - Cập nhật UI build version lên `1107-ui.7` (`scripts/core.jsxinc:4`, `Photoshop_Typeset.jsx:11`). Giữ nguyên 100% contract backend/RPC/approval/conflict.
  - Đã qua **33/33 JS tests**, **573/573 Python tests**, **7/7 bước smoke native trên Adobe Photoshop 26.11.7 bản `1107-ui.7`** (`crop_pref = [109, 185]` đúng tỷ lệ, `diffLine` nổi bật, đóng/mở `techToggle`, 0 byte đổi ở production) và được editor chấp thuận trực quan bố cục `1107-ui.7`.
- **Giới hạn / Blocker chụp ảnh màn hình:** `screencapture` bị macOS từ chối trong shell (`could not create image from display` — thiếu quyền Screen Recording cho terminal), nên chưa xuất được ảnh chụp cửa sổ ScriptUI; cần bạn mở trực tiếp trên gói pilot để xác nhận trực quan.

## 1c. P2 Pilot — Human Acceptance (Sẵn sàng cho editor thật)

- **Gói pilot cô lập sạch (chưa đụng quyết định giả lập):** `work/p2_pilot_25_sandbox/pilot_batch_25.json` (20 candidate trải đều Vol 31–33 + 5 conflict đại diện, `0` trang held-out, trỏ toàn bộ vào bản sao riêng trong `work/p2_pilot_25_sandbox/`).
- **Cách bạn thử trực tiếp 25 ứng viên thật:** Mở `Photoshop_Typeset.jsx` trong Photoshop → bấm `Nhập sửa tay…` (trong *Rà soát nhanh* hoặc *Dịch AI / project*) → chọn `work/p2_pilot_25_sandbox/pilot_batch_25.json`.
- **Chưa đo thời gian biên tập/100 bóng** và **không tự giả lập quyết định của bạn** để tạo corpus đã duyệt.

## 2. Kết quả Dry-Run trên bản sao 4 job Vol 31–33 (0 sai lệch)

Đối chiếu với số liệu mục tiêu R02/R04 (0 byte thay đổi trên cả bản gốc lẫn bản sao project Vol 31–33; chạy 2 lượt cho `candidate_id` giống nhau 100%):

| Chỉ số | Mục tiêu R02/R04 | Kết quả P2 Dry-Run | Sai lệch |
|---|---:|---:|---:|
| Lượt yêu cầu sửa (`old != after`) | 1.051 | **1.051** | 0 |
| Lượt khớp log kết quả (`result.json`) | 1.032 | **1.032** | 0 |
| Bóng thoại duy nhất (khớp log / yêu cầu) | 972 / 988 | **972 / 988** | 0 |
| `Project = old` | 861 | **861** | 0 |
| `Project = after` | 2 | **2** | 0 |
| `Khác cả hai` (`project_differs_both`) | 169 | **169** | 0 |
| Thiếu kết quả (`missing_result`) | 19 | **19** | 0 |
| Thao tác xóa có kết quả (`deletion`, `after == ""`) | 19 | **19** | 0 |
| Bóng bị ≥2 job cùng sửa (`multi_job_same_bubble`) | 60 bóng (120 lượt) | **60 bóng (120 lượt)** | 0 |
| Lượt nằm trên 15 trang held-out (`tools/eval_pages.json`) | 48 (41 + 7) | **48 (41 + 7)** | 0 |

### Phân rã theo từng job & hàng đợi đối soát

| Job | Trang | Yêu cầu | Khớp | Thiếu log | Project = old | Project = after | Khác cả hai | Xóa | Held-out |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Vol 31 · `image_compare` | 107 | 189 | 177 | 12 | 94 | 2 | 81 | 1 | 5 |
| Vol 32 · `image_compare` | 133 | 276 | 273 | 3 | 236 | 0 | 37 | 4 | 9 |
| Vol 33 · `image_compare` | 132 | 290 | 288 | 2 | 282 | 0 | 6 | 14 | 27 |
| Vol 31 · `dialogue_polish` | 118 | 296 | 294 | 2 | 249 | 0 | 45 | 0 | 7 |
| **Tổng** | **490** | **1.051** | **1.032** | **19** | **861** | **2** | **169** | **19** | **48** |

- **Hàng đợi Candidate (không có xung đột chặn):** **794** mục (757 ngoài held-out + 37 trên trang held-out đã gắn `corpus_eligible = False`). Không mục nào bị đánh dấu `human_approved`.
- **Hàng đợi Conflict (cần editor đối soát):** **257** mục (gồm 169 `project_differs_both`, 120 `multi_job_same_bubble`, 19 `missing_result`, 19 `deletion` — có giao nhau).
- **Lô thử nghiệm Pilot 25 ứng viên (`select_pilot_batch`):** Đã trích sẵn 25 mục không thuộc held-out (**20 candidate** phân bố đều qua Vol 31–33 + **5 conflict** đại diện gồm `multi_job_same_bubble`, `project_differs_both`, `deletion`) để thử workflow với editor thật trước khi mở rộng tới 100 bóng.

## 3. Kết quả kiểm thử & Smoke thực tế

- **Unit & failure tests (`tests/test_p2_feedback_importer.py` — 8 test, PASS 100%):**
  1. Ba ý định tường minh (`record_only`, `approve_lettering`, `approve_semantic`) + retry/import trùng cùng `decision_id` (idempotent, 0 history thừa) + từ chối tái sử dụng `decision_id` khác nội dung.
  2. Source revision stale bị từ chối.
  3. Profile revision stale & ngữ cảnh nhóm (`context`) stale đều bị từ chối.
  4. `Project = after` bỏ qua ghi đè text (`text_overwritten = False`) + sidecar discovery hợp lệ.
  5. Hai editor sửa đồng thời bị chặn bởi khóa lạc quan (`ConflictError`).
  6. Nhầm layer / lệch `region_id` bị từ chối.
  7. Hai job cùng sửa 1 bóng (`multi_job_same_bubble`), thao tác xóa (`deletion`), trang held-out (`corpus_eligible = False`) và project cũ thiếu metadata (`ambiguous_metadata`).
  8. Crash giữa `service.save` và ghi biên nhận ngoài + phục hồi bằng `feedback_reconcile` + retry qua `cli.dispatch` dưới `project_lock` (0 history thừa).
- **Smoke trên bản sao thật:**
  - Áp 3 ý định (`record_only` trên `005 B005`, `approve_lettering` trên `005 B003`, `approve_semantic` trên `006 B006`) qua `cli.dispatch` trên bản sao project Vol 31: cả 3 commit nguyên tử cùng biên nhận.
  - Quét sidecar `.lettering.json` trên bản sao Vol 35 trang `005`: khớp sạch `7/7` bóng vào hàng đợi candidate.

## 4. Acceptance criteria & Giới hạn

| Tiêu chí | Trạng thái |
|---|---|
| Đọc job & sidecar read-only, tái hiện đúng `1.051 / 1.032 / 972 / 861 / 2 / 169 / 19 / 19` | **ĐẠT** (0 sai lệch, 0 byte đổi ở bản gốc) |
| 0 tự duyệt `human_approved`, 0 tự ghi đè 861 câu, 0 tự chọn bản sửa cuối khi xung đột | **ĐẠT** |
| Phân biệt 3 ý định tường minh, bám contract H0, bảo toàn history/revision/context/profile | **ĐẠT** |
| Ghi quyết định cùng lần lưu project dưới lock; retry & phục hồi crash an toàn | **ĐẠT** |
| Chặn rò rỉ held-out (`tools/eval_pages.json`, 48 lượt) khỏi corpus | **ĐẠT** |
| Đo phút đối soát/100 bóng so với thao tác thủ công trên editor thật | **CHƯA ĐO** *(chưa có phiên editor thật thao tác trên lô pilot 25 ứng viên; không mô phỏng)* |

## 5. Phương án Rollback độc lập

- **Rollback độc lập `P2-B` (sau commit local `4f462b4`):**
  ```bash
  git revert 4f462b40e8accdfef2961900fa54678fed7cd47e
  ```
- **Rollback độc lập `P2-A` (sau commit local `c565336`):**
  ```bash
  git revert c565336fbb067bfcbf2c9555432d4031130a4124
  ```

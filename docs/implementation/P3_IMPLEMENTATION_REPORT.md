# MMT V5 — Báo cáo triển khai P3 (OCR Source Audit & Selective Visual OCR)

- **Ngày thực hiện:** 2026-12-10
- **Commit local độc lập (P3):** `ef5e963a7b278b44a138c4b301e8539db39325b3` (`ef5e963`, chưa push remote; cha trực tiếp là P7 `fcb4570`)
- **Chi phí API:** 0 request mạng / 0 API tốn phí (100% kiểm định & kiểm thử cục bộ offline).
- **Trạng thái nghiệm thu:** **ĐÃ COMMIT LOCAL `ef5e963` — PASS WITH CONDITIONS** *(chỉ stage 5 file P3; bảo toàn P7, P2-A/B, `prompts.py`, `qa.py`, sandbox P2 và production)*

---

## 1. Phạm vi thay đổi (5 file P3, 0 đụng vào `prompts.py`, `qa.py`, sandbox P2 hoặc production)

| File | Thay đổi chính |
|---|---|
| [manga_ai/translation/evidence.py](../../manga_ai/translation/evidence.py) | Thêm `is_sentinel()`, `classify_ocr_diff()` (tách 4 loại `exact` / `formatting_only` / `punctuation_only` / `substantive`, giữ nguyên văn bản gốc phục vụ kiểm toán), `visual_ocr_status()` và `valid_visual_ocr()` kiểm tra đồng thời `source_revision`, `image_digest`, `box` (crop geometry), `origin` và `status == 'proposed'`. |
| [manga_ai/translation/grouping.py](../../manga_ai/translation/grouping.py) | Nâng cấp `snapshot()`, `payload_for_group()` và `build_groups(..., pages_by_id=...)`: loại bỏ hoàn toàn `SENTINELS` và `raw_ocr` cũ của nguồn đã sửa tay/xác nhận (`verified`/`user_corrected`) khỏi `ocr_alternative`; chỉ đưa `visual_ocr` vào `independent_visual_transcription` khi vượt qua `valid_visual_ocr()`. |
| [manga_ai/translation/service.py](../../manga_ai/translation/service.py) | Sửa `_needs_visual_ocr()` qua `visual_ocr_reason()` (gỡ nhánh nổ 100% `based_on == 'baberu'` sau SP1, thay bằng tín hiệu rủi ro OCR tổng quát: rỗng/sentinel, số/đơn vị, ≥4 Kanji hoặc cụm tên+kính ngữ, ký tự nhiễu OCR ASCII phi-Nhật, câu dài mật độ Kanji cao `≥36` ký tự chữ-số & `≥8` Kanji, hoặc bất đồng thực chất với `raw_ocr` không phải sentinel); ghim `'box'` vào `visual_ocr`, kiểm `manifest_box == segment['box']` trong `_visual_ocr()`, dùng `classify_ocr_diff` trong `run_group()`, và bổ sung `audit_ocr_sources()` chỉ đọc tách riêng 3 chỉ số. |
| [manga_ai/cli.py](../../manga_ai/cli.py) | Thêm RPC chỉ đọc `translation_audit_ocr` gọi `service.audit_ocr_sources`. |
| [tests/test_p3_ocr_audit.py](../../tests/test_p3_ocr_audit.py) | 7 regression test phủ toàn bộ ma trận P3 (SP1 sentinel, sửa tay/xác nhận OCR, stale `source_revision`/`image_digest`, crop `box` đổi nhưng ảnh nguồn không đổi, thiếu `source_provenance`/visual provenance, tách lỗi định dạng/dấu câu vs lỗi thực chất giữ nguyên văn bản gốc, và tách 3 chỉ số đo). |

*(Ngoài phạm vi code P3: bổ sung thêm guard mốc thời gian lịch sử `enforce_historical_time` trong script đo chỉ đọc work/p2_pilot_25_sandbox/evaluate_pilot.py (`work/p2_pilot_25_sandbox/evaluate_pilot.py`) để không dùng bản sửa chưa tồn tại tại thời điểm dịch nhóm quá khứ; giữ nguyên trạng toàn bộ sandbox `pilot_batch_25.json` và 3 file project bản sao với 0 quyết định giả lập.)*

### Bảo toàn thay đổi local & dữ liệu production
- `manga_ai/translation/prompts.py`: giữ nguyên blob SHA `11f5256f71fbbcd7728ea76ab246c7ca464ac586`.
- `manga_ai/translation/qa.py`: giữ nguyên blob SHA `e1c7d43e2379c73a250f4a626244a35012c46a9e`.
- Production Vol 35 `project_e1732ead21249f9f.json`: SHA-256 trước và sau kiểm định không đổi (`61215f69c767626f2934e375d3dec252e6677f7937498a83a2640b4c473908b2`).

---

## 2. Kết quả chạy toàn bộ Regression Tests

| Bộ test | Kết quả | Ghi chú |
|---|---|---|
| `tests/test_p3_ocr_audit.py` | **7/7 PASS** | Phủ đủ SP1 sentinel, sửa tay/verified, stale revision/digest, crop `box` đổi giữ nguyên `original.png`, thiếu provenance, phân loại diff, tách 3 chỉ số. |
| Toàn bộ Python test suite (`unittest discover`) | **589/589 PASS** (`7,29 s`) | Gồm `test_visual_ocr.py`, `test_integrated_review.py`, `test_translation_continuity.py`, `test_p7_snapshot_scan_ahead.py`, `test_p2_feedback_importer.py`, `test_h0_approval_contract.py`. |
| Toàn bộ JS test suite (`tests/test_*.js`) | **34/34 PASS** | 0 regression trên Photoshop/JSX tests. |

---

## 3. Audit toàn bộ 145 segment Vol 35 — Tách riêng 3 chỉ số (Trước vs Sau P3)

Kiểm định chỉ đọc trên toàn bộ **30 trang / 145 segment** Vol 35 (`142` unreviewed, `3` excluded; 0 API gọi mạng, không dùng tập held-out để tinh chỉnh):

### A. So sánh 3 chỉ số tách biệt (Mô phỏng trạng thái hiện hành sau SP1 `skip_tesseract=True`)

| Chỉ số (tách biệt, không đồng nhất) | Trước P3 (sau SP1) | Sau P3 (sau SP1) | Thay đổi |
|---|---:|---:|---|
| **1. Tỷ lệ segment đủ điều kiện Vision** (`vision_eligibility`) | **142 / 145 (97,93%)** | **31 / 145 (21,38%)** | **−78,2%** segment phải kiểm Vision |
| **2. Số request Vision batch ước tính** (`vision_requests`, 4 trang / ≤ 8 crop/request) | **21 request** | **7 request** | **−66,7%** request ước tính *(không diễn giải thành chi phí API thực tế)* |
| **3a. Sentinel lọt vào `ocr_alternative` của prompt** (`prompt_payload_ocr`) | **142 / 142 (100%)** | **0 / 142 (0%)** | Loại bỏ **100%** nhiễu sentinel |
| **3b. Stale `visual_ocr` lọt vào prompt** | Không kiểm tra | **0** *(chặn triệt để theo revision/digest/box/provenance)* | Đạt tuyệt đối |
| **3c. Dung lượng dữ liệu OCR đưa vào prompt** (`total_prompt_ocr_chars`) | **74.547 ký tự** | **68.592 ký tự** | **−5.955 ký tự (−8,0%)** nhiễu thừa |

### B. Audit trực tiếp trên bản project Vol 35 gốc (trước SP1, có `raw_ocr` Tesseract cũ + `35` `visual_ocr` đã lưu)
- `vision_eligibility`: **41 / 145 (28,28%)** (`num_kanji_or_name: 25`, `long_dense_kanji: 6`, `raw_disagreement: 5`, `raw_katakana_prefix: 5`; so với `36 / 145 = 24,83%` cũ trước SP1 nhờ bắt thêm nhóm bóng dài mật độ Kanji cao).
- `vision_requests` thực sự còn cần chạy (chưa cache, chưa thuộc run): **5 segment / 1 request**.
- `prompt_payload_ocr`: `sentinel_ocr_alternatives = 0`, `stale_visual_ocr_blocked = 0`, `with_valid_visual_ocr = 32` *(3 segment có `visual_ocr` đã bị loại `excluded`)*.
- `visual_diff_kinds` trên 35 lượt `visual_ocr` đã lưu (bảo toàn 100% văn bản gốc để kiểm toán):
  - `exact`: **10**
  - `formatting_only` (chỉ khác xuống dòng/khoảng trắng): **3**
  - `punctuation_only` (chỉ khác dấu chấm lửng/dấu câu): **6**
  - `substantive` (khác ký tự thực chất): **16**
- `issues_summary`: `{}` (0 lỗi lệch `manifest`/`box`/`image_digest`/`source_revision` trên project Vol 35 gốc).
- **3 ca đối chứng R03 (`005 B006`, `021 B005`, `027 B004`):** xác nhận cả 3 ca đều có đủ toàn văn `segment.jp` đưa vào translation prompt (`0` thiếu OCR), `005 B006` (`punctuation_only`) và `027 B004` (`formatting_only`) không gắn cờ `ocr_suspect` giả, còn `021 B005` không kích hoạt Vision.

---

## 4. Phân tích Recall, False Positive & False Negative (Trung thực, không overfit)

### A. Bảo toàn 6 lỗi OCR thật đã biết trong Vol 35 (6/6 ở trạng thái chưa `excluded` — **không diễn giải thành recall OCR tổng thể 100%**)

> [!IMPORTANT]
> **Giới hạn diễn giải bắt buộc:**
> 1. Bắt được **6/6 lỗi đã biết trên Vol 35** chỉ chứng minh không làm mất recall trên tập đối chứng đã quan sát — **tuyệt đối không diễn giải thành recall OCR tổng thể 100%** (trên 16 ca khác biệt thực chất của Vol 35 vẫn còn 3 FN được báo cáo bên dưới).
> 2. Mức giảm **−66,7% số request Vision batch ước tính** (`21 → 7`) là ước lượng số lượng batch đóng gói trên tập Vol 35 — **không diễn giải thành mức tiết kiệm chi phí API thực tế** (vì chi phí thật phụ thuộc số token ảnh/output, retry mạng và phân bố từng tập truyện).
> 3. Nhãn `punctuation_only` chỉ mô tả việc phần chữ-số trùng khớp sau chuẩn hóa — **không mặc định `punctuation_only` không ảnh hưởng ngữ nghĩa** (ví dụ `!` vs `?` hay `…` vs `。` có thể đổi sắc thái/ý định câu; toàn bộ văn bản gốc `jp` và `visual_ocr.main_text` luôn được giữ nguyên phục vụ kiểm toán).

| Trang / Vùng | Baberu `jp` (lỗi thật) | `visual_ocr` (proposed) | P3 sau SP1 | Lý do tổng quát (không hardcode) |
|---|---|---|---|---|
| `014.jpg B002` | `…会社名義の貧産だし…` | `…会社名義の資産だし…` | **Bắt được** | `num_kanji_or_name` (cụm 4 Kanji `会社名義`) |
| `014.jpg B005` | `…不動産や様なんか…` | `…不動産や株なんか…` | **Bắt được** | `num_kanji_or_name` (cụm 4 Kanji `個人名義`) |
| `025.jpg B001` | `MENU@\n歩く速さで` | `MENU②\n歩く速さで` | **Bắt được** *(khi `unreviewed`)* | `ocr_artifact_char` (ký tự nhiễu `@`) |
| `026.jpg B001` | `２世はの廃棄物処理問題を考える会` | `21世紀の廃棄物処理問題を考える会` | **Bắt được** | `num_kanji_or_name` (chữ số + 7 Kanji) |
| `027.jpg B001` | `…感謝されるしよぉ絵も入ってくるべさ` | `…銭も入ってくるべさ` | **Bắt được** | `long_dense_kanji` (54 ký tự, 14 Kanji) |
| `027.jpg B002` | `…頼みの網の林業…一石二鳥…` | `…頼みの綱の林業…一石二鳥…` | **Bắt được** | `num_kanji_or_name` (cụm 4 Kanji `一石二鳥`) |

### B. False Negative (3 / 16 ca `substantive` không kích hoạt P3 sau SP1)
1. **`005.jpg B001`** (`'うん．．．イヤら～～！！'` vs `'イヤーッ！！'`): thoại cảm thán kana ngắn (9 ký tự chữ-số, 0 Kanji, 0 số, 0 ký tự nhiễu ASCII sau khi loại dấu `～` tiếng Nhật thông thường khỏi danh sách ký tự nhiễu).
2. **`007.jpg B002`** (`'会長あのォ'` vs `'あのォ会長'`): bóng ngắn 5 ký tự bị đảo thứ tự 2 cột dọc ngắn (`会長` / `あのォ`).
3. **`021.jpg B001`** (`'ななんだッありゃ'` vs `'なんだッありゃ'`): bóng kana ngắn 8 ký tự có lắp chữ (`ななんだ`), bản Baberu thực chất giữ nguyên sắc thái nói lắp tốt hơn.

*Chủ động không thêm heuristic đặc thù cho 3 ca bóng kana ngắn này để tránh overfit và tránh kéo tỷ lệ Vision quay lại mức cao.*

### C. False Positive (trên tập 35 segment đã có `visual_ocr` trong Vol 35)
- **11 / 35** segment được P3 chọn sau SP1 có `visual_ocr` trùng hoàn toàn (`exact`: 5), chỉ khác dấu câu (`punctuation_only`: 4) hoặc chỉ khác xuống dòng (`formatting_only`: 2).
- Trong 11 ca này, **2 ca** vẫn mang lại giá trị bổ sung là **furigana** (`005 B006: 大内→おおうち`, `027 B004: 代議士→せんせい`), còn **9 ca** không tạo thay đổi văn bản hay furigana (đều là bóng có số/cụm ≥4 Kanji/kính ngữ — đánh đổi chấp nhận được để giữ recall cao cho số và tên riêng).

---

## 5. Phương án Rollback độc lập (chỉ hoàn tác P3)

- **Hoàn tác commit local độc lập P3 (bảo toàn tuyệt đối `H0`, `P1`, `P2-A`, `P2-B`, `P7`, `prompts.py`, `qa.py`, sandbox P2 và production):**
  ```bash
  git revert ef5e963a7b278b44a138c4b301e8539db39325b3
  ```
  *(Tuyệt đối không dùng `git reset --hard` hay `git checkout -- .` để tránh ảnh hưởng các sửa local không liên quan.)*

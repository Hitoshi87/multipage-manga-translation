# MMT V5 — P3 Technical Design & Regression Test Plan (OCR Source Audit & Selective Visual OCR)

- **Ngày lập:** 2026-12-10
- **Baseline Git HEAD:** `main@fcb45707276ee3696498708d4469308ef3a1580f` (độc lập hoàn toàn với sandbox P2 Pilot)
- **Trạng thái:** **Kế hoạch kỹ thuật & Test Plan (Read-only, chưa sửa production code, 0 API tốn phí)**
- **Dữ liệu đối chiếu (chỉ đọc):** Project Vol 35 `project_e1732ead21249f9f.json` (`30` trang, `145` segment, `130` kết quả run, SHA-256 `61215f69c767626f2934e375d3dec252e6677f7937498a83a2640b4c473908b2`).

---

## 1. Bằng chứng đối chiếu thực tế từ source & Vol 35 (Read-only Audit)

Đối chiếu trực tiếp chuỗi `manifest → segment.jp + source_provenance + source_revision → visual_ocr → grouping.snapshot / payload_for_group → crop` tại `fcb4570` phát hiện **4 phát hiện kỹ thuật có thể kiểm chứng ngay bằng dữ liệu hiện có**:

### Phát hiện A (Nghiêm trọng — Regression từ SP1 `skip_tesseract=True`): Vision OCR nổ 100% ở các tập mới
- Tại [service.py](../../manga_ai/translation/service.py#L395-L413) (`_needs_visual_ocr`):
  - Khi `raw_ocr` là chuỗi rỗng hoặc nằm trong `SENTINELS` (`'[AI tìm thấy chữ — cần kiểm tra]'`, `'[OCR chưa đọc được]'`, `'Vùng thủ công'`), nhánh so sánh Tesseract `if raw and raw not in SENTINELS:` bị bỏ qua và rơi xuống dòng 412:
    ```python
    return (segment.get('source_provenance') or {}).get('based_on') == 'baberu'
    ```
  - **Hệ quả đo được:**
    - Trên Vol 35 cũ (`2846331`, trước SP1): chỉ **3/145** segment có `raw_ocr` là sentinel nên `_needs_visual_ocr` kích hoạt trên **36/145 (`24,8%`)** segment.
    - Trên pipeline hiện hành sau SP1 (`skip_tesseract=True`): **100% segment** mới đều có `raw_ocr` là sentinel → dòng 412 trả `True` cho **142/142 (`100%`)** segment Baberu chưa duyệt (gấp **~4× số request Vision OCR**, kể cả câu ngắn rõ như `"はい！"` hay `"今日はいい天気です"`).

### Phát hiện B (Nhiễu prompt dịch): `grouping.snapshot()` bơm chuỗi sentinel & `raw_ocr` cũ vào translation prompt
- Tại [grouping.py](../../manga_ai/translation/grouping.py#L15-L18) (`snapshot`):
  ```python
  raw = segment.get('raw_ocr')
  if isinstance(raw, str) and raw.strip() and raw.strip() != segment['jp'].strip():
      result['ocr_alternative'] = {'text': raw, 'status': 'unverified', ...}
  ```
- **Hai lỗi thực tế:**
  1. Không loại `SENTINELS`: sau SP1, mọi segment gửi vào translation prompt đều bị đính kèm `ocr_alternative: {'text': '[AI tìm thấy chữ — cần kiểm tra]', ...}` gây nhiễu token & ngữ cảnh.
  2. Khi editor đã sửa tay hoặc xác nhận OCR (`source_status in ('verified', 'user_corrected')`), `raw_ocr` cũ sai vẫn bị gửi vào prompt dưới tên `ocr_alternative`.

### Phát hiện C (Kiểm chứng 3 ca âm R03 & phân loại 35 lượt `visual_ocr` trên Vol 35)
- Kiểm tra toàn bộ `130/130` kết quả run Vol 35: `same_source(row, segment)` đạt **130/130** (`0` stale).
- Kiểm tra đúng **3 ca R03** (`005 B006`, `021 B005`, `027 B004`):
  - Cả 3 ca đều có **đủ toàn văn tiếng Nhật trong `segment.jp` và trong `target['jp']` gửi vào translation prompt** (chỉ `manifest['regions'][i]['source']` từ Tesseract cũ bị cụt).
  - `005 B006` (`大内さん乱暴は．．．`) và `027 B004` (`なんでも今日のために藤原代議士が特別に手配した料理人が作っているとのこった`) vẫn bị gọi `visual_ocr` và trả về **cùng nội dung tiếng Nhật** (chỉ khác `……`/`\n` và furigana). Cả 3 ca là đối chứng âm (lỗi thuộc nhóm Clean ở P5, **không coi là lỗi thiếu OCR và không tự kích hoạt Vision retry**).
- Phân loại toàn bộ **35** segment có `visual_ocr` trên Vol 35:
  - **10/35** khớp `segment.jp` từng ký tự.
  - **9/35** chỉ khác khoảng trắng/xuống dòng/dấu chấm lửng (`……` vs `．．．`, `\n`) — không gắn `ocr_suspect`.
  - **16/35** khác ký tự thực chất — trong đó có **6 lỗi chữ Kanji/số Baberu có thật** ảnh hưởng trực tiếp nghĩa dịch (`014 B002: 貧産→資産`, `014 B005: 様→株`, `026 B001: ２世は→21世紀`, `027 B001: 絵→銭`, `027 B002: 網→綱`, `025 B001: MENU@→MENU②`), và ngược lại có ca Baberu đúng còn Vision rớt chữ (`020 B001: 元気になって` vs `元気にって`) chứng minh `visual_ocr` phải luôn giữ trạng thái `proposed`, tuyệt đối không tự ghi đè `segment.jp`.

### Phát hiện D (Khoảng trống kiểm tra provenance & stale `visual_ocr` trước khi đưa vào prompt)
- `grouping.snapshot()` (`L14`) đưa `segment['visual_ocr']` thẳng vào `independent_visual_transcription` trong translation prompt mà không kiểm tra lại `visual_ocr['based_on_revision'] == segment['source_revision']` và `visual_ocr['image_digest'] == page['image_digest']`. Nếu project cũ/migrate còn sót `visual_ocr` cũ hoặc thiếu `source_provenance`, dữ liệu lỗi thời có thể lọt vào prompt hoặc bật cờ `ocr_suspect` sai.

---

## 2. Phạm vi thiết kế đề xuất cho P3 (Không tăng API mặc định, ưu tiên dữ liệu cục bộ)

1. **Tách hàm kiểm định OCR cục bộ không gọi API (`audit_ocr_sources(project, page_ids=None)`):**
   - Đối chiếu read-only từng segment theo chuỗi `manifest → segment.jp → source_revision → source_provenance → visual_ocr (revision + image_digest) → payload_for_group → crop (box + original.png digest)`.
   - Phân loại rõ từng nguồn bằng chứng: `baberu`, `tesseract`, `visual_ocr (proposed)`, `user_corrected/verified`, hoặc `missing_provenance` / `stale_visual_ocr` / `manifest_box_mismatch`.
   - Gắn cờ cục bộ vào hàng đợi review hiện hữu thay vì gọi thêm API.
2. **Sửa `_needs_visual_ocr(segment)` (`service.py:395`) chống Vision retry thừa:**
   - Giữ nguyên chặn tuyệt đối với `source_status in ('verified', 'user_corrected', 'excluded')` (0 gọi Vision khi editor đã sửa tay/xác nhận).
   - Loại bỏ dòng `return (segment.get('source_provenance') or {}).get('based_on') == 'baberu'` vốn kích hoạt 100% sau SP1.
   - Chỉ chọn Vision crop khi có **tín hiệu rủi ro OCR cục bộ rõ ràng** trên `segment.jp` hoặc bất đồng nguồn có thực:
     - `jp` rỗng hoặc thuộc `SENTINELS`;
     - Chứa số/đơn vị đếm, chuỗi `>= 4` chữ Kanji hoặc cụm tên `2–4` Kanji + kính ngữ (`さん/さま/様/君/ちゃん/先生`);
     - Ký tự bất thường/nhiễu OCR trong thoại Nhật (ví dụ ASCII lạc `@`, `#`, `$`, `%`, chữ Latin đơn lẻ lẫn giữa Kanji/Kana như `MENU@`, ký tự thay thế ``);
     - Bất đồng thực chất giữa `raw_ocr` (chỉ khi **không** thuộc `SENTINELS` và `ocr_evidence.origin == 'tesseract'`) với `jp` (chưa có `source_status` xác nhận).
   - Bảo toàn khả năng phát hiện các ca lỗi Kanji/số thật trên Vol 35 (`014 B002`, `014 B005`, `026 B001`, `027 B001`, `027 B002`, `025 B001`) đồng thời cắt hoàn toàn nổ 100% Vision sau SP1 trên các bóng thoại ngắn sạch.
3. **Làm sạch dữ liệu OCR đưa vào translation prompt (`grouping.py:8-31`):**
   - Không gắn `ocr_alternative` nếu `raw_ocr` nằm trong `SENTINELS`, hoặc nếu `source_status in ('verified', 'user_corrected')`.
   - Chỉ gắn `independent_visual_transcription` khi `visual_ocr` khớp `based_on_revision == segment['source_revision']` (và khớp `image_digest` ở mức trang khi có), tránh lọt `visual_ocr` stale vào prompt dịch.
   - Không đổi hành vi `visual_ocr` chỉ ở trạng thái `proposed` (không tự ghi đè `segment.jp` hay `human_approved`).

---

## 3. Kế hoạch kiểm thử & Ma trận Regression Tests cho P3 (`tests/test_p3_ocr_audit.py`)

Mọi test chạy 100% offline (0 API tốn phí), dùng fixture cô lập và snapshot read-only của Vol 35:

| Nhóm test | Ca kiểm thử cụ thể | Kết quả kỳ vọng |
|---|---|---|
| **1. OCR đã sửa tay / xác nhận** | Segment có `source_status='user_corrected'` hoặc `'verified'` (kể cả chứa số `1800円` hoặc 4+ Kanji) | `_needs_visual_ocr` trả `False`; `visual_ocr_page`/`batch` gọi provider **0 lần**; `grouping.snapshot()` **không** bơm `raw_ocr` cũ vào `ocr_alternative`; `edit_source` xóa `visual_ocr` cũ. |
| **2. Thay đổi `source_revision` & stale `visual_ocr`** | Segment có `visual_ocr` gắn `based_on_revision` cũ (hoặc `image_digest` đổi) sau khi sửa `jp` hoặc re-index | `audit_ocr_sources` báo `stale_visual_ocr`; `grouping.snapshot()` **không** đưa `visual_ocr` stale vào prompt (`independent_visual_transcription` vắng mặt); `same_source` phát hiện lệch revision đúng contract. |
| **3. Thiếu `source_provenance` / legacy project** | Segment không có khóa `source_provenance` (`None` hoặc thiếu khóa) từ project cũ | Không crash; `audit_ocr_sources` gắn nhãn `missing_provenance`; `_needs_visual_ocr` không gọi Vision mù quáng nếu `jp` sạch và ngắn, nhưng vẫn giữ cảnh báo review cục bộ. |
| **4. Chống Vision retry thừa (SP1 `skip_tesseract=True` & 3 ca R03)** | (a) Segment Baberu câu ngắn sạch (`"はい！"`, `"今日はいい天気です"`) với `raw_ocr = '[AI tìm thấy chữ — cần kiểm tra]'`; (b) 3 ca Vol 35 `005 B006`, `021 B005`, `027 B004` đã có đủ `jp` trong project | (a) `_needs_visual_ocr` trả `False` (không nổ 100% Vision sau SP1), prompt **không** chứa sentinel `ocr_alternative`; (b) `021 B005` không kích hoạt Vision, `audit_ocr_sources` xác nhận cả 3 ca khớp `segment.jp` trong prompt (không gán lỗi thiếu OCR). |
| **5. Giữ recall trên lỗi OCR thật (Positive cases Vol 35)** | Replay offline trên `014 B002` (`貧産`), `014 B005` (`様`), `025 B001` (`MENU@`), `026 B001` (`２世は`), `027 B001` (`絵`), `027 B002` (`網`) và ca `jp` rỗng/sentinel | Các ca chứa số/Kanji dài/ký tự nhiễu `@`/rỗng vẫn được nhận diện rủi ro; mismatch thực chất giữa `jp` và `visual_ocr` vẫn gắn `ocr_suspect` + `needs_review`; **không** tự ghi đè `jp`. |
| **6. Toàn vẹn crop & đối chiếu tọa độ** | Thay đổi `original.png` hoặc `region['box']` trong manifest so với segment đã index | `audit_ocr_sources` và `visual_ocr` từ chối với lỗi rõ ràng (`image_digest` / `box` mismatch), bảo toàn project JSON. |
| **7. Giữ nguyên số lần gọi API mặc định** | Chạy lại toàn bộ `tests/test_visual_ocr.py`, `tests/test_integrated_review.py`, `tests/test_translation_continuity.py` | 100% PASS; số lượt `call_provider` không tăng (và giảm mạnh trên batch Baberu sau SP1). |

---

## 4. Chỉ số đánh giá khi triển khai P3 (Chờ duyệt triển khai)

- **Tỷ lệ kích hoạt Vision OCR trên tập Baberu sau SP1 (`skip_tesseract=True`):** đo trước/sau trên toàn bộ 145 segment Vol 35 (giả lập `raw_ocr = sentinel` như pipeline hiện hành) — kỳ vọng hạ từ **`100%` (`142/142`)** xuống nhóm rủi ro thực sự (`~25%–35%`) trong khi vẫn giữ các ca lỗi thật đã xác nhận.
- **Tỷ lệ nhiễu sentinel `ocr_alternative` trong prompt dịch:** giảm từ **`100%` xuống `0%`**.
- **Tỷ lệ ghi đè nguồn đã duyệt (`verified`/`user_corrected`):** bắt buộc **`0`**.
- **Số lần gọi API mặc định tăng thêm:** bắt buộc **`0`**.
- **Bước kế tiếp sau P3:** Đánh giá `P4-A` (ngắt cụm tiếng Việt trong `layout_plan.py` & `core.jsxinc`) để giảm thời gian sửa lettering. Không mở `P6` / Story Memory / RAG / mở rộng concurrency khi chưa có số liệu P2 Pilot chứng minh nhu cầu.

# Kế hoạch nâng cấp chất lượng dịch cho MMT (Multipage Manga Translation)

> Cập nhật 13/12/2026. Quy tắc tên ở bản kế hoạch cũ đã hết hiệu lực với The Chef. Dùng Ajisawa cho 味沢 và Shinjuku cho địa danh 新宿. Xem [trạng thái đợt 5](../runtime/upgrade-status.md).

> Viết để copy cho model nhỏ hơn code. Mọi đường dẫn tính từ `.`. Số dòng ghi theo code hiện tại, có thể lệch vài dòng sau khi sửa, hãy `grep` lại tên hàm.

## 0. Tóm tắt

**Kết luận chính:** phần lớn lỗi nằm ở **ngữ cảnh người nói/người nghe, đọc nhầm chữ trên ảnh, và lượt biên tập quá dè dặt**. Thêm danh sách từ cấm gần như không giúp. Hướng đáng làm nhất là:

1. **Sửa chỗ lượt rà đang hỏng** (Vol 33: 8/90 nhóm rà thất bại âm thầm).
2. **Cho model quyền nói "khung này không có thoại"** để hết bịa chữ ở bóng trống.
3. **Biên tập theo cảnh có mẫu thoại đã chốt** (few-shot lấy từ chính ~755 sửa tay của bạn), không dựa regex.
4. **Cast theo cảnh (mỗi Menu)** lấy ý từ Lilyzono nhưng có mốc thời gian để không lộ spoiler.
5. **Đo bằng benchmark trên 12–15 trang đã rà tay** trước khi mở rộng.

Thứ tự làm: `WP0 → WP1 → WP2 → WP3 → WP5 → WP4a → (đo) → WP6 → WP7`. WP4b chỉ làm nếu số đo cho thấy WP4a chưa đủ.

---

## 1. Chẩn đoán dựa trên dữ liệu thật

### 1.1 Phân loại lỗi trong 755 sửa tay đã ghi lý do (Vol 31–33, đợt đọc ảnh gốc)

Phân loại bằng từ khóa trong cột `reason`, chỉ là ước lượng thô. Nhóm "xưng hô" có thể bị tính hơi dư.

| Nhóm lỗi | Số bóng | Tỉ lệ |
|---|---|---|
| Xưng hô / người nói / người nghe | 231 | ~31% |
| Văn cứng, đồng vị, phẩy vụn, lặp đuôi | 140 | ~19% |
| Sai nghĩa, dịch từng chữ, thiếu/sót ý | 101 | ~13% |
| Tên riêng, furigana, OCR | 67 | ~9% |
| Bóng trống / bịa thoại / trùng | 39 | ~5% |
| Thán từ, tiếng khóc, SFX | 24 | ~3% |
| Chưa phân loại | 153 | ~20% |

Dữ liệu gốc nằm ở:
- `work/chef31_image_compare_20261209/job-edit.json`
- `work/chef32_image_compare_20261209/job-edit.json`
- `work/chef33_image_compare_20261209/job-edit.json`
- `work/chef31_dialogue_polish_20261209/job-edit.json` (294 sửa văn nói, chưa có cột `reason`)

Mỗi mục có `page`, `id`, `old`, `after`, `reason`. Đây là **tập vàng** để làm few-shot và benchmark.

### 1.2 Nguyên nhân gốc trong code

| # | Vấn đề | Bằng chứng | Vị trí |
|---|---|---|---|
| A | Lượt rà bị cắt cứng `timeout=min(timeout,90)`, `retries=0`. Thất bại thì giữ bản nháp, chỉ gắn cờ. | Vol 33: 82 hoàn tất, 8 thất bại / 90 nhóm | `manga_ai/translation/continuity.py` hàm `review`, dòng gọi `call(...)` |
| B | Prompt rà nói "giữ câu đúng, chỉ sửa lỗi nguồn / người / xưng hô", và `INTEGRATED_REVIEW` nói "Do not shorten for lettering". Câu cứng nhưng "đúng nghĩa" thì không bị sửa. Hai lệnh còn **mâu thuẫn** với `LETTERING_FIT` ở bản nháp. | Vol 31–33 vẫn còn 140 câu cứng sau rà | `continuity.py` (`REVIEW_INSTRUCTION`, `INTEGRATED_REVIEW`), `prompts.py` (`LETTERING_FIT`) |
| C | `validate_response` từ chối `vi` rỗng, trừ khi nguồn không có chữ/số. Model không có cách hợp lệ để nói "khung này không có thoại", nên bịa "Nói mới nhớ," / "Và,". | 39 bóng bịa/trống được phát hiện ở Vol 31–33 | `manga_ai/translation/qa.py` khối kiểm tra `r['vi'].strip()` (~dòng 87–94) |
| D | Payload luôn gửi `speaker: unknown`, `addressee: unknown` cho mọi bóng. Xưng hô hoàn toàn do model đoán. | 231 sửa xưng hô | `manga_ai/translation/grouping.py` hàm `payload_for_group` (~dòng 34) |
| E | `cast.py` có sẵn nhưng bị chặn bởi `unsafe_cast_snapshot` vì cast cũ lộ nội dung trang sau. Nên không có bảng nhân vật nào được dùng. | `prompts.py` chú thích "must not enter a global prompt until retrieval has a verifiable time boundary" | `manga_ai/translation/service.py` hàm `unsafe_cast_snapshot` (~dòng 50), `cast.py` |
| F | `source_evidence` từ vision chỉ là `proposed`. Khi nó khác OCR thì chỉ gắn cờ, bản dịch vẫn dựa trên OCR nhiễu. | `Katari/Kyo` thay vì `Miyako`, `Yoshihiko` thay vì `Masahiko`, `Kaiida` thay vì `Kaieda` | `service.py` ~dòng 731–736 |
| G | Glossary viết điều kiện "chỉ khi nói về nhân vật chính" nên model bỏ qua. Vol 34 trang 004 và 149 vẫn có `Anh Ajisawa`. | Quan sát trực tiếp khi quét Vol 34 | profile `glossary`, `manga_ai/translation/dialogue.py` |
| H | Sửa tay xong chỉ ghi vào PDF và `.lettering.json`, **không ghi lại vào `project_*.json`**. Bộ nhớ hội thoại `dialogue_memory` ưu tiên `human_approved` nhưng không có dòng nào như vậy. | Không có `human_approved` nào từ ~755 sửa | `continuity.py` hàm `dialogue_memory` |
| I | Bản dịch không vừa cỡ chữ nhỏ nhất: 7/133 trang Vol 32, 1/132 Vol 33, 2 trang Vol 31. Model không biết ngân sách chữ của từng khung. | Lỗi "bản dịch không vừa cỡ nhỏ nhất" | `grouping.py` (đã có `box` trong target), `core.jsxinc` |
| J | Vol 33 sinh ra 20 trang font cũ `000SamaritanTB` thay vì `000SamaritanTallTB 13pt`. | Kiểm tra PDFKit | nơi tạo `job.json` / preset font, cần `grep -rn "SamaritanTB"` trong `scripts/`, `Photoshop_Typeset.jsx`, preset UI |

### 1.3 Nhận xét về bản của Codex

**Đồng ý:**
- Cảnh báo regex chỉ giúp xếp ưu tiên rà, không sửa được câu. Ví dụ "Uchino Yuji, người mở đường…" và "Tôi, nói thật, cũng, không, biết." đều lọt.
- Lỗi bóng trống chưa dứt: trả `vi` rỗng kèm cờ vẫn bị từ chối. Đây đúng là mục C.
- Nên dùng lượt rà sẵn có, không thêm API cho toàn tập.
- Đo trên 12–15 trang đã rà tay, chấm theo thứ tự: sai nghĩa/sai người nói → xưng hô → tự nhiên → số bóng sửa tay → thời gian API.

**Bổ sung từ audit này:**
- Mục A (lượt rà âm thầm thất bại) và B (prompt rà tự mâu thuẫn) là hai lỗi rẻ nhất để sửa mà Codex chưa nêu.
- Mục H cho thấy tập sửa tay của bạn chưa được tái dùng. Đây là tài nguyên quý nhất.
- Mỗi **Menu** của The Chef là một truyện ngắn khép kín (~20 trang, bị ngăn bởi trang tiêu đề). Đó là đơn vị "cảnh" tự nhiên để làm cast mà không lộ spoiler xuyên Menu.

---

## 2. Học gì từ Lilyzono

| Lấy | Không lấy |
|---|---|
| Quét nhân vật và cặp xưng hô hai chiều trước khi dịch (ý tưởng), kèm gửi ảnh đánh số để nhận người nói. | Không dựng lại web Studio hay reader. |
| Chọn model dịch offline (Hy-MT3, Index-Translate) về sau. | Không thay luồng V4, vì nó có kiểm tra revision, checkpoint, bộ nhớ có lọc. |
| Sổ tay thuật ngữ do người dùng sửa được. | Không tin điểm số "chưa xác minh" của Lilyzono, chưa có benchmark công khai. |

Điều chỉnh khi áp dụng: Lilyzono quét **cả chương**. MMT phải thêm **mốc thời gian** (`valid_from_page`) để một quan hệ chỉ được dùng từ trang mà nó thực sự được tiết lộ. Ví dụ Joji và Ken ở Vol 32 chỉ đổi sang `anh – em` sau trang 152.

---

## 3. Các gói công việc

Mỗi gói có: mục tiêu, việc cần làm, nghiệm thu. Làm tuần tự, mỗi gói chạy xong bộ test trước khi sang gói sau:

```
.venv/bin/python -m unittest discover -s tests -p "test_*translation*.py"
.venv/bin/python -m unittest tests.test_cast
```

### WP0 · Benchmark và bộ chấm điểm (0.5 ngày) — làm trước

**Mục tiêu:** có con số "trước" để biết mỗi gói có ích không.

Việc cần làm:
1. Tạo `tools/eval_gold.py`. Đọc ba file `job-edit.json` ở mục 1.1, gom thành `gold = [{vol, page, id, jp_ref(old), good(after), reason}]`.
2. Chọn cố định **15 trang** đa dạng, ghi vào `tools/eval_pages.json`:
   - Vol 32 Menu 7 (Joji và Ken, trang 141–155)
   - Vol 33 Menu 1 (vợ chồng Sekiguchi, 008–022) và Menu 6 (Hayata và vợ chồng chủ quán, 115–125)
   - Vol 31 Menu 3 (Migita, 050–067)
   - Vol 32 Menu 2 (cái bóng bịa "Khì khì", 033)
   - Vol 33 Menu 4 (Saeko và Yumiko, 077–090)
3. Cho mỗi biến thể pipeline, dịch lại 15 trang trong **cùng project, cùng OCR, cùng ảnh, cùng model**. Xuất `tools/out/eval_<variant>.json`.
4. Chấm: với mỗi bóng trong `gold`, tính `difflib.SequenceMatcher` giữa đầu ra và `good`, so với giữa `old` và `good`. Đếm **bóng đã được sửa đúng hướng** (gần `good` hơn `old`) và **bóng bị làm xấu đi**.
5. Báo cáo thêm: số cờ `needs_review`, số `dialogue_review_failed`, token và giây API.

Nghiệm thu: chạy `python tools/eval_gold.py --variant baseline` ra bảng số liệu. Đây là mốc 0.

> Chỉ số chính là **số bóng còn phải sửa tay trên 100 bóng**. Đây là phép đo gần nhất với thời gian biên tập thật.

### WP1 · Sửa lượt rà hỏng (0.5 ngày)

**Mục tiêu:** 8/90 nhóm Vol 33 thất bại phải về 0.

Việc cần làm trong `continuity.py` hàm `review`:
1. Đổi `timeout` từ `min(timeout, 90)` thành `min(max(timeout, 120), 180)`. Đổi `retries` thành 1.
2. Nếu lần đầu thất bại do timeout hoặc JSON lỗi, **thử lại một lần với payload gọn hơn**: bỏ `image_context`, bỏ `causal_ledger`, rồi cắt `dialogue_memory` về nửa.
3. Ghi lý do chi tiết vào `review_meta['error']`, giữ nguyên hành vi "giữ bản nháp và đánh cờ" khi vẫn thất bại.
4. Thêm `tools/rereview_failed.py`. Quét `project_*.json`, tìm nhóm có `attempts[-1].dialogue_review.status` thuộc `failed` hoặc `skipped_input_limit`, đặt nhóm về `pending` và chạy lại. Nhờ `bilingual.cached_draft` (khóa theo chữ ký payload) nên **bản nháp được dùng lại, chỉ tốn lượt rà**.

Nghiệm thu:
- Test mới trong `tests/test_translation_*.py`: mô phỏng lượt 1 timeout, lượt 2 thành công, kiểm tra `status == 'completed'`.
- Chạy `rereview_failed.py` trên Vol 33: số `failed` còn lại giảm xuống gần 0.

### WP2 · Quyền nói "khung này không có thoại" (1 ngày)

**Mục tiêu:** hết bịa "Và,", "Nói mới nhớ," ở khung trống mà không phá câu `...` thật.

Việc cần làm:
1. `qa.py`: thêm `'no_dialogue'` vào `FLAGS`. Trong `validate_response`, **cho phép `vi == ""` khi và chỉ khi** `'no_dialogue' in flags`. Sửa điều kiện kiểm tra entry để không từ chối trường hợp này.
2. `prompts.py`: thêm `no_dialogue` vào `OUTPUT` (danh sách cờ cho phép) và một quy tắc trong `NATURAL_VIETNAMESE`: *"Nếu ảnh được cung cấp và khung được đánh số rõ ràng không chứa lời thoại tiếng Nhật (nền trắng, mặt, trời, hiệu ứng), trả `vi` rỗng với cờ `no_dialogue`. Dấu `...` hay `!?` thật sự có trong ảnh là lời phản ứng, giữ lại, không dùng cờ này."*
3. `service.py` sau khi nhóm hoàn tất: với dòng có `no_dialogue`, **chỉ khi** `vision_mode != 'off'` và OCR nguồn là rác (không có chữ cái, kana, kanji) hoặc `visual_ocr` rỗng, thì đặt `segment['source_status'] = 'excluded'` kèm `exclusion = {'auto': True, 'reason': 'no_dialogue_model'}`. Dùng lại hàm sẵn có `exclude_source` (dòng ~241). Vòng xuất ở dòng ~1076 đã bỏ qua phần tử `excluded`.
4. Nếu không đủ điều kiện ở bước 3, đánh `needs_review` và **không đưa vào mapping**. Đừng tự bịa bản dịch.

Nghiệm thu:
- Test: `vi=""` với `no_dialogue` hợp lệ; `vi=""` không cờ vẫn lỗi; nguồn chỉ có `……` trả `...` vẫn hợp lệ.
- Benchmark: các bóng trống đã biết (Vol 31 `009 B002`, `108 B006`, `115 B005`; Vol 32 `046 B005`, `058 B008`; Vol 33 `059 B001`, `125 B004`) phải ra rỗng hoặc bị loại.

### WP3 · Mở rộng kiểm tra tự động (1 ngày)

**Mục tiêu:** xếp thứ tự ưu tiên rà tay, không phán xét chất lượng.

Trong `qa.py` hàm `qa_warnings` thêm cảnh báo (đều là gợi ý, không chặn):
- `choppy_commas`: từ 3 dấu phẩy trở lên trong câu dưới 12 từ, hoặc từ 2 mệnh đề một-từ liên tiếp giữa các dấu phẩy. Bắt "Tôi, nói thật, cũng, không, biết."
- `ai_appositive` tổng quát hơn: `^<Tên riêng>,\s+(người|kẻ|một|nguyên là|tức)\b` và `,\s+(người|kẻ)\s+\w+`. Bắt "Uchino Yuji, người mở đường…".
- `glossary_leftover`: đọc danh sách `forbidden_terms` của profile (trường mới, dạng danh sách chuỗi Latin như `Ajisawa`, `Ajizawa`). Có trong bản dịch thì cảnh báo. Thêm bước sửa tất định trong `dialogue.py` thay chính xác `Ajisawa`/`Ajizawa` bằng `Shinjuku`, kèm ghi `_text_adjustments`, giống cách `strip_honorifics` đang làm. Trường mới phải thêm vào danh sách trường hợp lệ ở `service.py` (~dòng 105–127).
- `repeated_particle`: cùng đuôi `đấy` hoặc `nhỉ` ở từ 2 bóng liền kề cùng người nói.

Nghiệm thu: test cho mỗi cảnh báo, gồm đúng hai câu Codex đã thử. Chạy trên Vol 34 phải bắt được `Anh Ajisawa` ở `004` và `149`.

### WP5 · Ngân hàng mẫu thoại và tên đã xác minh (1 ngày) — làm trước WP4a

**Mục tiêu:** dạy model "thế nào là tự nhiên" bằng đúng giọng của bạn.

Việc cần làm:
1. `tools/build_style_bank.py` đọc bốn `job-edit.json`, phân loại theo `reason` và theo regex, xuất `style_bank.json`:
   `{"appositive":[{old,new}], "choppy":[...], "literal_idiom":[...], "interjection":[...], "address":[...], "name":[...]}`
   Chọn tối đa 2–3 cặp ngắn mỗi nhóm, ưu tiên cặp mà `after` ngắn hơn hoặc bằng `old`.
2. Thêm trường profile `style_examples` (chuỗi, tối đa 1500 ký tự) và thêm vào `FIELDS` trong `prompts.py`, cùng danh sách kiểm tra ở `service.py` dòng ~105–127. `compose()` đặt phần `STYLE_EXAMPLES` ngay sau `STYLE_PROMPT`. Ghi chú trong phần này: *"Đây là minh họa về nhịp và độ tự nhiên, không phải nội dung cần chép."*
3. Sinh `verified_names` (tên đã xác minh qua furigana): `Miyako`, `Masahiko`, `Mayuko`, `Kaieda`, `Kudo Yoko`, `Mitsutomo`, `Hatayama`, `Koganemochi`, `Tanigami Hiroshi`, `Inugami Eisuke`, `Sushizen`, `Kikuzushi`… Nối vào `glossary` của profile The Chef. Đây là cách chống trôi tên **xuyên tập**, vì mỗi tập là một project riêng nên bộ nhớ trong project không giúp được.

Mẫu few-shot ban đầu (chỉnh tay trước khi dùng):

| Trước | Sau |
|---|---|
| Người tôi muốn nhờ anh nấu cho ăn là mẹ tôi. | Tôi muốn nhờ anh nấu một bữa cho mẹ tôi. |
| Ông ấy mướn một người tên Matoba, nguyên là đầu bếp khách sạn hạng nhất, làm đầu bếp riêng… | Ông ấy thuê hẳn một cựu đầu bếp khách sạn hạng nhất tên Matoba về làm bếp riêng… |
| Tôi, nói thật, cũng, không, biết. | Nói thật là tôi cũng không biết. |
| `カエルの子はカエル` → con ếch đẻ ra ếch | Quả nhiên cha nào con nấy. |

Nghiệm thu: `compose()` có đúng một phần `STYLE_EXAMPLES`; test `tests/test_translation_contracts.py` thêm kiểm tra; payload vẫn nằm dưới `max_input_chars`.

### WP4a · Nâng cấp prompt của lượt rà tích hợp (0.5 ngày, **không thêm API**)

Việc cần làm trong `continuity.py`:
1. Viết lại `INTEGRATED_REVIEW` thành lời nhắc của **biên tập viên**: kiểm nghĩa trước (phủ định, chủ thể, thuật ngữ), sau đó **bắt buộc viết lại** câu dịch từng chữ, câu đồng vị, câu phẩy vụn thành văn nói. Thêm một dòng tường minh: *"Quy tắc 'giữ câu đúng' không áp dụng cho câu cứng, calque hay kiểu văn viết."*
2. **Bỏ** dòng "Do not shorten for lettering". Thay bằng ràng buộc mềm: *"Độ dài bản sửa không vượt quá 110% bản nháp."* Điều này dẹp mâu thuẫn với `LETTERING_FIT`.
3. Thêm yêu cầu xử lý xưng hô theo **chiều A → B trong cảnh**, được đổi khi quan hệ thật sự đổi (ví dụ Joji và Ken sau khi nhận ra nhau).
4. Truyền thêm vào payload của lượt rà các cặp hỏi–đáp liền kề (tối đa ±3 lượt) để model thấy cuộc hội thoại.

Nghiệm thu: chạy WP0 với `--variant integrated_v2`. **Chỉ giữ lại nếu** số bóng "làm xấu đi" không tăng và số bóng "sửa đúng hướng" tăng.

### WP4b · Lượt biên tập riêng chỉ cho bóng bị cờ (làm **chỉ khi** WP4a chưa đủ)

Tạo `manga_ai/translation/polish.py`. Sau lượt rà, nếu nhóm còn bóng mang cảnh báo WP3 thì gọi **một** lần cho riêng các bóng đó cộng lân cận ±3, kèm `style_examples`. Chấp nhận thay đổi chỉ khi: placeholder khớp, độ dài ≤ 110%, không đổi đại từ nếu chưa được duyệt. Lưu `_polish_original` để hoàn tác. Chi phí tăng nhỏ vì chỉ gọi khi có bóng bị cờ.

### WP6 · Cast theo cảnh có mốc thời gian (2 ngày) — ý tưởng lấy từ Lilyzono

**Mục tiêu:** thay `speaker/addressee: unknown` bằng gợi ý có nguồn, mà không lộ spoiler.

Việc cần làm:
1. **Cảnh = Menu.** Phát hiện ranh giới bằng các trang không có bóng thoại mà `build_groups` đã bỏ qua (trang tiêu đề, trang tranh). Ví dụ Vol 32: các trang 25–26, 47–49, 69, 91–92, 113, 118, 135, 157.
2. Mỗi Menu gọi **một lần** (vision) để lập cast. Tái dùng `cast.py` nhưng bỏ chặn `unsafe_cast_snapshot` bằng cách giới hạn phạm vi theo cảnh. Đầu ra bổ sung:
   - `characters[]` với tên đọc theo furigana hoặc bảng tên trên ảnh.
   - `relations[]` có `a_calls_b`, `b_calls_a` **và `valid_from_page`** (trang quan hệ được bộc lộ).
   - `speaker_proposals[]`: `{segment_id, speaker_id, addressee_id, confidence}`.
3. Trong `grouping.payload_for_group`, chỉ lấy `relations` có `valid_from_page` nhỏ hơn hoặc bằng trang đầu của nhóm hiện tại. Nếu có đề xuất người nói, điền `speaker.status = 'proposed'` thay cho `unknown`. Vẫn nhắc rõ trong prompt đây là **gợi ý, không phải bằng chứng**, đúng nguyên tắc sẵn có trong `REVIEW_INSTRUCTION`.
4. Chiều xưng hô lưu theo cặp có hướng, hai chiều độc lập.
5. Cast chỉ là gợi ý cho đến khi người dùng xác nhận (giữ cơ chế `confirmed/rejected` của `cast.py`).

Nghiệm thu: chạy WP0 với `--variant scene_cast`. Soi riêng các cảnh:
- Vol 32 Menu 7 (Joji và Ken): trước trang 152 không dùng `anh – em`, sau đó mới dùng.
- Vol 33 Menu 1: vợ chồng Sekiguchi giữ `anh – em` suốt.
- Vol 33 Menu 6: Hayata xưng `em`, gọi vợ chủ quán là `chị`.

Rủi ro: model sai người nói thì làm xấu hơn. Vì vậy chỉ bật sau khi WP4a đã đo xong, và mặc định để cờ `proposed`.

### WP7 · Đồng bộ sửa tay về project (0.5–1 ngày)

Tạo `tools/import_verified_edits.py`. Đọc `job-edit.json` và `result.json` của một đợt sửa, ánh xạ `(page, region id)` sang `segment id` trong `project_*.json`, ghi `lettering_translation = after` và `status = 'human_approved'`. Từ đó `dialogue_memory` (đã ưu tiên `human_approved`) và `export` dùng đúng bản đã chốt.

Lưu ý: mỗi tập là một project nên cách này **chỉ giúp trong cùng tập**. Giá trị xuyên tập đến từ `style_examples`, `verified_names` và bảng xưng hô ở WP5.

### WP8 · Các lỗi nhỏ đã thấy (làm xen kẽ)

- **J (font):** `grep -rn "SamaritanTB"` trong `scripts/`, `Photoshop_Typeset.jsx`, `manga_ai/*.py` và preset UI. Đổi mặc định của The Chef sang `000SamaritanTallTB` cỡ 13 pt. Mục tiêu là hết phải chạy lại bước nâng font sau mỗi tập.
- **I (cỡ chữ):** mỗi target đã có `box`. Tính `char_budget` gần đúng từ diện tích khung và cỡ chữ cho phép, truyền vào payload dưới dạng gợi ý "tối đa khoảng N ký tự". Chỉ làm sau khi WP4a xong, vì WP4a đã dẹp mâu thuẫn độ dài.
- **G:** khi sửa glossary, viết `Ajisawa/Ajizawa → Shinjuku` **không kèm điều kiện**, và dựa vào `forbidden_terms` ở WP3.

---

## 4. Thứ tự và ngân sách

| Bước | Gói | Công sức | Thêm API? |
|---|---|---|---|
| 1 | WP0 baseline | 0.5 ngày | 15 trang × 1 lần |
| 2 | WP1 sửa lượt rà | 0.5 ngày | Không (dùng lại bản nháp đã lưu) |
| 3 | WP2 `no_dialogue` | 1 ngày | Không |
| 4 | WP3 cảnh báo | 1 ngày | Không |
| 5 | WP5 style bank và tên | 1 ngày | Không |
| 6 | WP4a prompt rà mới | 0.5 ngày | Không (dùng lượt rà sẵn có) |
| — | **Đo lại bằng WP0, quyết định tiếp** | 0.5 ngày | 15 trang × 1–2 lần |
| 7 | WP6 cast theo Menu | 2 ngày | +1 lần vision mỗi Menu (~8 lần/tập) |
| 8 | WP7 đồng bộ sửa tay | 0.5–1 ngày | Không |
| 9 | WP4b (nếu cần) | 1 ngày | Chỉ nhóm có bóng bị cờ |

Tổng khoảng 7–9 ngày công nếu làm hết. Giá trị cao nhất nằm ở 5 bước đầu (4 ngày), phần lớn không tốn thêm API.

## 5. Việc **không** nên làm

- Không thêm lượt API mới cho toàn tập trước khi có số đo từ WP0.
- Không siết thêm danh sách từ cấm như giải pháp chính. Regex chỉ để xếp ưu tiên.
- Không dựng bộ nhớ cốt truyện xuyên tập (L4/L5) khi chưa có số liệu cho thấy lỗi ngữ cảnh xa là đáng kể. Lỗi quan sát được đều nằm trong phạm vi một Menu.
- Không tự động áp bản sửa vào PDF mà không có bước người duyệt, dù là `human_approved` hay `proposed`.
- Không sao chép toàn bộ kiến trúc Lilyzono.

## 6. Khối lệnh copy cho model nhỏ

```
Bạn đang sửa repo Multipage Manga Translation tại
.
Đọc file kế hoạch mmt_translation_upgrade_plan.md và thực hiện ĐÚNG MỘT gói WP mỗi lượt,
theo thứ tự WP0, WP1, WP2, WP3, WP5, WP4a. Chưa làm WP6/WP7/WP4b khi chưa có lệnh.

Quy tắc bắt buộc:
1. Trước khi sửa một hàm, grep tên hàm để xác nhận vị trí hiện tại. Số dòng trong kế hoạch chỉ gần đúng.
2. Mỗi gói phải có test mới hoặc test sửa trong tests/test_translation_*.py, rồi chạy:
   .venv/bin/python -m unittest discover -s tests -p "test_*translation*.py"
   .venv/bin/python -m unittest tests.test_cast
   Tất cả phải PASS trước khi báo xong.
3. Không đổi hợp đồng JSON đầu ra (id, vi, flags). Chỉ được thêm cờ no_dialogue theo WP2.
4. Không ghi tên nhân vật hay xưng hô riêng của The Chef vào prompts.py. Chỉ đặt chúng trong profile
   (glossary, address_policy, style_examples, forbidden_terms).
5. Không gọi API thật nếu chưa được yêu cầu. Dùng mock như tests đang làm (mock providers.urlopen).
6. Không đụng vào dataset-manga/*, không sửa file PDF của các tập đã xong.
7. Cuối mỗi gói báo: file đã sửa, test đã chạy, và nêu rõ phần nào chưa kiểm chứng được.
8. Nếu một bước mâu thuẫn với code thực tế, dừng lại và hỏi, không tự đổi thiết kế.
```

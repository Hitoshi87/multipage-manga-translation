# MMT V5 — P4-A Typesetting Audit, Semantic Design & A/B Test Plan (Vietnamese Line Breaking)

- **Ngày lập:** 2026-12-10
- **Baseline Git HEAD:** `main@ef5e963a7b278b44a138c4b301e8539db39325b3` *(sau H0, P1, P2-A, P2-B, P7, P3 — chưa sửa production code P4-A, 0 API tốn phí)*
- **Trạng thái:** **Kế hoạch kỹ thuật & Test Plan — CHỜ REVIEW TRƯỚC KHI TRIỂN KHAI**
- **Dữ liệu kiểm định (chỉ đọc, 0 held-out):** 27 sidecar `.pdf.lettering.json` đã xuất thật bằng Adobe Photoshop trên Vol 35 (`000`–`027`, font `MTOAstroCity-Regular`, **118 bóng thoại**, **96 bóng nhiều dòng**, **302 điểm ngắt dòng**). Tập held-out `tools/eval_pages.json` (Vol 31/32/33) bị loại hoàn toàn, không dùng để tinh chỉnh thuật toán.

---

## 1. Audit thuật toán ngắt dòng hiện tại (`layout_plan.py` & `scripts/core.jsxinc`)

Hai bộ lập kế hoạch hiện song hành và được khóa parity qua [test_layout_plan_parity.py](../../tests/test_layout_plan_parity.py):
- Python: [manga_ai/layout_plan.py](../../manga_ai/layout_plan.py#L10-L119) (`FUNCTION_WORDS`, `VI_COMPOUNDS`, `wrap_scored`, `plan_layout`, `layout_candidates`).
- ExtendScript ES3: [scripts/core.jsxinc](../../scripts/core.jsxinc#L1212-L1285) (`HYPHEN_SPLIT`, `VI_COMPOUNDS`, `wrapScored`, `planLayout`, `placedLinesFit`).

### 7 điểm yếu cấu trúc đã xác minh trực tiếp trong source

1. **Bỏ qua ranh giới mệnh đề (`ends_clause`):** `wrap_scored` hiện không ưu tiên ngắt dòng tại dấu câu cuối vế (`,`, `.`, `!`, `?`, `;`, `:`, `…`). Hệ quả: nếu ngắt giữa cụm từ cho độ lệch bề rộng ít hơn vài pixel so với ngắt sau dấu phẩy, DP sẽ chọn ngắt giữa cụm từ (ví dụ `gật đầu, hãy | để ta…`, `để mượn đồ | dùng... Thật | là…`).
2. **Không khóa tên riêng & danh xưng + tên riêng:** Không có luật cấu trúc cho cặp từ viết hoa liền nhau (`Goto | Industries`) hoặc danh xưng/xưng hô tiếng Việt + tên riêng (`bà | Ouchi`, `ông | Genkurou`, `ông | Shinjuku`, `Nghị sĩ | Fujiwara`).
3. **Không khóa số đi kèm đơn vị / lượng từ:** Chưa có ràng buộc cho `<số / số từ> + <đơn vị / lượng từ>` (`100 | yên`, `3 | tháng`, `21 | tuổi`, `ba | giờ`, `thế kỷ | 21`).
4. **Danh sách hư từ `FUNCTION_WORDS` quá hẹp (chỉ 12 từ) và thiếu ngữ cảnh từ đứng trước:** Hiện chỉ có `và, của, với, cho, từ, để, về, là, một, các, những, tự`; thiếu hoàn toàn các phó từ thời/phủ định/mệnh lệnh/giới từ phổ biến (`đang, sẽ, đã, không, chẳng, chả, hãy, đừng, chớ, rất, bị, ở, tại, trong, trên, dưới, như, bằng, rằng, nếu, vì, mỗi, mọi, cái, mà`). Ngoài ra không kiểm tra từ đứng trước (dẫn tới phạt nhầm khi hư từ là vế sau của từ ghép như `tự do`).
5. **Trọng số phạt tách từ ghép quá nhẹ (`0.35`) và bỏ qua dấu câu xen giữa:**
   - Trong `wrap_scored` (`L96, L102`), dấu câu cuối `last` bị cắt trước khi ghép `pair`, khiến `"cảm, ơn"` vẫn bị xem là từ ghép, trong khi phạt `+0.35` thường **thua** chi phí độ lệch bề rộng `((W - w)/W)^2` ở bóng dọc hẹp → ngay cả từ đã có sẵn trong `VI_COMPOUNDS` như **`quyết | định`** (`007 B004`) vẫn bị cắt đôi!
   - Thiếu hoàn toàn cơ chế nhận diện **từ láy tiếng Việt** theo thuật toán (`om | sòm`, `áy | náy`, `bối | rối`, `ngập | ngừng`) và thiếu nhiều từ ghép thông dụng (`phục vụ`, `giám đốc`, `tai nạn`, `quay lại`, `ý kiến`, `trẻ con`, `chỗ này`, `chuyện gì`, `nhưng mà`).
   - Danh sách `VI_COMPOUNDS` hiện có một số từ thiên về ẩm thực ở cuối dòng 29 (`hương vị`, `món ăn`, `nguyên liệu`, `thực khách`, `chủ quán`) nhưng lại thiếu các cụm phổ thông toàn diện.
6. **Chưa bảo vệ tiểu từ cuối câu đứng trơ một mình ở dòng cuối:** Các tiểu từ tiếng Việt (`mà!!`, `vậy?`, `chứ!`, `à...`, `nữa.`, `quá...`, `lên!`, `nhé!`, `ạ.`, `đấy.`) bị rơi lẻ một mình ở dòng cuối; hiện chỉ có phạt yếu `len(bare) <= 3 → +0.5` (bỏ sót `chứ!`, `đấy!`, `thôi!`, `không?`, `vậy?`, `nữa.`).
7. **Không nên tự phá vỡ các bảo vệ cứng sẵn có:** Giữ nguyên `placedLinesFit` (chống tràn bóng), `page_size_cap`, `lineCount` override của editor, `metricKey` font cache, `SMOOTHING`, và native `LayerKind.TEXT` editable.

---

## 2. Số liệu lỗi ngắt dòng thực tế trên Vol 35 (Baseline hiện hành — 118 bóng / 96 bóng nhiều dòng / 302 điểm ngắt)

Kết quả audit read-only toàn bộ 27 sidecar `.pdf.lettering.json` đã xuất thật bằng Photoshop:

| Loại lỗi ngắt dòng | Số lần (trên 302 điểm ngắt / 96 bóng nhiều dòng) | Tỷ lệ | Ví dụ thực tế trên Vol 35 |
|---|---:|---:|---|
| **1. Tách từ ghép / từ láy tiếng Việt** | **26** | 8,6% điểm ngắt | `027 B004: phục \| vụ` · `007 B004: quyết \| định` · `007 B003: giám \| đốc` · `008 B002: tai \| nạn` · `006 B008: om \| sòm` · `006 B005: ý \| kiến` · `006 B009: trẻ \| con` · `004 B001: quay \| lại` |
| **2. Hư từ treo cuối dòng** | **21** | 7,0% điểm ngắt | `005 B002: đừng \| ăn vạ` · `006 B003: đang \| xảy ra` · `007 B005: không \| được`, `sẽ \| ở` · `007 B008: hãy \| để` · `010 B003: đang \| làm` · `010 B007: đang \| chuẩn bị` |
| **3. Bỏ lỡ ranh giới dấu câu kế cận** | **20** | 6,6% điểm ngắt | `006 B008: chẳng biết, nhưng \| cố ép` · `007 B008: gật đầu, hãy \| để ta` · `011 B002: Hừm... Phải \| dời` & `đồ \| dùng... Thật \| là` |
| **4. Tách tên riêng / danh xưng + tên riêng** | **4** | 1,3% điểm ngắt | `007 B003: Goto \| Industries...` · `019 B006: bà \| Ouchi` · `022 B003: ông \| Genkurou` · `027 B007: ông \| Shinjuku,` · `027 B004: Nghị sĩ \| Fujiwara` |
| **5. Tiểu từ cuối câu rơi lẻ dòng cuối** | **7** | 7,3% bóng nhiều dòng | `006 B002: Là Taiichi / mà!!` · `006 B003: xảy ra / vậy?` · `016 B005: lý vậy / chứ!` · `017 B002: Ồ, vậy / à...` |
| **6. Dòng cuối lẻ 1 từ đơn (orphan)** | **23** | 24,0% bóng nhiều dòng | `005 B002: nữa.` · `005 B003: lên!` · `005 B006: quá...` · `006 B007: già!?` · `007 B003: Industries...` |
| **7. Tách số + đơn vị / lượng từ** | **0** *(trên 27 trang đầu Vol 35)* | 0% *(cần fixture kiểm thử riêng)* | Cần khóa tổng quát cho `100 yên`, `3 tháng`, `20 năm`, `50%`, `thế kỷ 21`, `3 giờ` cho các tập/trang sau |
| **8. `sizeException` (hạ dưới `normalMin`)** | **9 / 118 bóng** | 7,6% bóng | Ví dụ `005 B001: Khôngggg~~!!` (`42,35` vs `48,21`) do từ đơn kéo dài theo bề ngang bóng — không phải lỗi ngắt dòng |

---

## 3. Phương án thiết kế P4-A — Chấm điểm ngắt dòng theo ngữ nghĩa (Không hardcode *The Chef*)

Toàn bộ cơ chế chấm điểm được viết song song bit-for-bit giữa Python (`layout_plan.py`) và ExtendScript ES3 (`scripts/core.jsxinc`, **không dùng `String.prototype.normalize()`** vì ES3 không có):

### A. Hàm tính điểm ngắt dòng mềm theo 6 lớp ngữ nghĩa phổ quát
Tại mỗi điểm ngắt tiềm năng giữa `L = words[par][end]` và `R = words[par][end + 1]` (với `before = words[par][end - 1]` nếu `end > start`):

1. **Ranh giới mệnh đề / dấu câu (`ends_clause(L)`):**
   - Khi `L` kết thúc vế câu (`,`, `.`, `!`, `?`, `;`, `:`, `…`, kể cả trước ngoặc đóng `”’)`): áp dụng phạt `0` và **ưu đãi nhẹ** (`−0.18`, được chặn dưới sao cho chi phí cục bộ mỗi dòng không âm `>= 0`) để ưu tiên ngắt đúng nhịp câu thay vì cắt giữa cụm từ ngay sát dấu câu.
2. **Tên riêng & Danh xưng + Tên riêng (cấu trúc thuần túy, 0 tên nhân vật hardcode):**
   - Nếu không có dấu câu xen giữa `L` và `R`:
     - Cặp từ viết hoa chữ cái đầu liền kề ở giữa câu (`isTitleCase(L) && isTitleCase(R)` với `end > 0`), **hoặc**
     - Danh xưng/chức danh tiếng Việt tổng quát (`ông, bà, anh, chị, em, cô, chú, bác, cậu, bé, thầy, cô, ngài, lão, sĩ, đốc, trưởng, phó, sư, tướng, vua`) đi trước từ viết hoa chữ cái đầu (`R`)
     → cộng phạt mềm **`+0.55`**.
3. **Số + Đơn vị / Lượng từ & Cụm thứ tự (`thế kỷ 21`, `tầng 3`):**
   - Không có dấu câu xen giữa:
     - (`L` là số chữ số `\d+([.,]\d+)?` hoặc số từ đóng `một..mười, vài, mấy, nửa, cả, trăm, nghìn, ngàn, vạn, triệu, tỷ, tỉ`) đi trước đơn vị/lượng từ phổ quát (`yên, đồng, đô, %, giờ, phút, giây, ngày, tuần, tháng, năm, tuổi, lần, người, vị, cái, chiếc, con, tầng, phòng, mét, cm, km, kg, g, ml, lít, phần, món, chén, bát, ly, đĩa`), **hoặc**
     - Danh từ thứ tự (`thế kỷ, tầng, chương, tập, phần, số, phòng, bàn, hạng, loại`) đi trước số chữ số (`21`, `3`, `1`)
     → cộng phạt mềm **`+0.55`**.
4. **Hư từ dẫn mở rộng (`LEADING`, ~42 từ đóng) có kiểm tra từ đứng trước:**
   - Chỉ phạt khi không có dấu câu xen giữa `L` và `R`, `bare(L) in LEADING`, **và** `(before, L)` không phải một từ ghép/từ láy (`!joined(before, L)`)
   → cộng phạt mềm **`+0.45`**.
5. **Từ láy thuật toán + Từ ghép tiếng Việt phổ thông (có notice MIT nếu kế thừa một phần từ Lilybeta `vi_words.py`):**
   - Chỉ kiểm tra khi **không có dấu câu xen giữa** `L` và `R` (sửa lỗi cũ bỏ qua dấu phẩy).
   - **Từ láy thuật toán (`is_vi_reduplication(a, b)`):** dùng bảng ánh xạ 60 nguyên âm có dấu thanh (tách thanh điệu, giữ `ă/â/ê/ô/ơ/ư`, thuần ES3 + Python, 100% deterministic) kiểm tra cùng vần khác phụ âm đầu (`om sòm`, `áy náy`, `bối rối`, `ngập ngừng`, `nhẹ nhàng`) hoặc láy hoàn toàn (`từ từ`, `luôn luôn`).
   - **Từ ghép phổ thông lõi (`VI_COMPOUNDS`):** chỉ giữ từ ghép tiếng Việt phổ thông đa thể loại (kết hợp lõi MMT hiện có + phần từ phổ thông từ Lilybeta MIT `app/core/vi_words.py` kèm nguyên văn MIT notice + nhóm từ phổ thông còn thiếu như `phục vụ`, `giám đốc`, `tai nạn`, `hội nghị`, `xử lý`, `địa phương`, `giao thông`, `nghị sĩ`, `thế kỷ`, `chính phủ` — **tuyệt đối không hardcode từ/tên riêng đặc thù của The Chef**).
   → cộng phạt mềm **`+0.55`** (đủ mạnh để không thua độ lệch bề rộng nhỏ như `quyết | định`, nhưng vẫn mềm để bóng rất hẹp vẫn vừa mà không sụp cỡ chữ).
6. **Bảo vệ tiểu từ cuối câu & dòng cuối lẻ 1 từ:**
   - Nếu dòng tiếp theo là dòng cuối cùng (`row + 1 == len(widths) - 1`) và chỉ còn đúng 1 token (`end + 1 == len(words[par]) - 1`) thuộc nhóm tiểu từ kết câu (`PARTICLES`: `ạ, à, ừ, nhé, nha, nhỉ, hả, hở, hử, chứ, đấy, đây, đó, vậy, thế, đi, nào, thôi, cơ, kìa, luôn, chưa, không, nữa, quá, lên, rồi, mà, nè`) → cộng phạt mềm **`+0.70`**.
   - Giữ nguyên phạt sẵn có cho dấu mở ngoặc (`+2.0`), dấu lửng đơn (`+1.0`), ngắt trong ngoặc kép (`+0.4`), tách gạch nối (`+0.25`) và dòng đơn ≤3 ký tự (`+0.5`).

### B. Cân bằng kích thước font, hình dạng khối chữ & khả năng đọc
- **Không đổi** cơ chế tìm cỡ chữ lớn nhất (`plan_layout` binary search + `SMOOTHING` + `layout_candidates` với hệ số đánh đổi cỡ chữ `1.2 * (1 - size/largest)`), để phạt ngữ nghĩa chỉ dịch chuyển vị trí ngắt dòng hoặc tối đa hạ 1 bước nhỏ khi thực sự tránh được lỗi ngắt cụm xấu, **không bao giờ** làm cỡ chữ giảm sâu bất thường hoặc vượt `minSize`.
- **Giữ nguyên** `placedLinesFit`, `page_size_cap`, `lineCount` override của editor, font metrics cache (`metricKey`) và native `LayerKind.TEXT`.

---

## 4. Kế hoạch kiểm thử & Benchmark A/B trên Adobe Photoshop 26.11.7 thật

### A. Unit & Parity Tests (100% offline, 0 API tốn phí)
1. **Parity tuyệt đối Python ↔ ExtendScript JS (`tests/test_layout_plan_parity.py` + `tests/test_p4a_vi_typesetting.py`):**
   - Kiểm tra trùng khớp từng dòng (`lines`), `size`, `axis`, `baseline`, `fill`, `selectionScore` trên cả:
     - Toàn bộ fixture cũ (`test_layout_plan_parity.py`, `test_lettering_planner.js`, `test_uniform_font_size.js`, `test_symbol_fallback.js`),
     - Fixture mới cho **6 lớp ngữ nghĩa**: từ ghép (`027 B004` `"phục vụ"`, `"giám đốc"`, `"tai nạn"`, `"quyết định"`), từ láy thuật toán (`"om sòm"`, `"bối rối"`), tên riêng/danh xưng (`"Nghị sĩ Fujiwara"`, `"bà Ouchi"`, `"Goto Industries"`), số + đơn vị (`"100 yên"`, `"3 tháng"`, `"thế kỷ 21"`, `"50%"`), hư từ có/không từ ghép trước (`"đang xảy ra"` vs `"tự do đi"`), tiểu từ cuối câu (`"Là Taiichi mà!!"`), ranh giới dấu câu (`"gật đầu, hãy để ta…"`),
     - **Thử sai hai chiều:** bóng rất hẹp buộc phải cắt (phải vẫn vừa, **0 overflow / 0 trả `None`**) vs bóng đủ chỗ (phải giữ trọn cụm).
     - Giữ khoảng trắng bắt buộc, dấu tiếng Việt (`ẤỮộgj`), `lineCount` override của editor.

### B. Benchmark A/B trên bản sao cô lập Vol 35 bằng Adobe Photoshop 26.11.7 thật
- **Dữ liệu đo:** Bản sao cô lập các trang **ngoài held-out** của Vol 35 (tối thiểu **≥ 100 bóng thoại liên tiếp** từ `004`–`027`, gồm `027 B004`, `007 B003`, `008 B002`, `006 B008`, `005 B001`, `006 B010`, font thật `MTOAstroCity-Regular`, contour thật từ manifest Vol 35). Tuyệt đối không sửa file production và không dùng `tools/eval_pages.json`.
- **Hai biến thể:**
  - **A (Baseline `ef5e963`):** `wrap_scored` / `wrapScored` hiện hành.
  - **B (P4-A Semantic):** chấm điểm 6 lớp ngữ nghĩa trên cùng font, contour, mapping và phiên bản Photoshop 26.11.7.
- **Các chỉ số đo (tách biệt, không suy diễn):**
  1. **Tỷ lệ lỗi ngắt cụm tổng & từng nhóm** (trên 302 điểm ngắt / ≥100 bóng): tách từ ghép/từ láy, hư từ treo, tách tên riêng/danh xưng, tách số+đơn vị, tiểu từ rơi dòng cuối, bỏ lỡ dấu câu.
  2. **Overflow / Glyph bounds / Native editability:** kiểm tra thực tế trên PDF/PSD mở lại bằng Photoshop 26.11.7 thật (`placedLinesFit`, `LayerKind.TEXT`, 0 cắt dấu tiếng Việt, 0 tràn bóng, 0 mất layer ngoài vùng).
  3. **Phân bố cỡ chữ (`font size` p50, min, số ca `sizeException`, độ lệch cỡ trung bình B vs A):** yêu cầu cỡ chữ p50 không sụt quá **3%** và không tăng số ca `sizeException` vô lý.
  4. **Thời gian typeset (`text_layer_creation` & tổng `build` bằng `MTA.perf`):** yêu cầu overhead tính toán DP của `wrapScored` không làm tăng thời gian typeset đáng kể (≤ 3%).
  5. **Thời gian sửa tay của editor:** chỉ ghi nhận nếu có người đánh giá/editor thật chấm cặp A/B mù trên tập mẫu; nếu chưa có lượt chấm thật của editor, ghi rõ **"chưa đo thời gian sửa tay thật"**, tuyệt đối không giả lập.

### C. Tiêu chí nghiệm thu đề xuất cho P4-A
- **100% parity** Python (`layout_plan.py`) ↔ JS (`scripts/core.jsxinc`) trên toàn bộ suite cũ + mới.
- Giảm **≥ 50%** lỗi ngắt cụm ngữ nghĩa tự động (từ ghép/từ láy, hư từ treo, tên riêng, số+đơn vị, tiểu từ rơi cuối dòng) trên tập ≥ 100 bóng Vol 35.
- **0 overflow mới**, **0 cắt dấu tiếng Việt**, **100% giữ native `LayerKind.TEXT` editable** khi mở lại trong Adobe Photoshop 26.11.7.
- Cỡ chữ p50 giữ ổn định (độ lệch trong ±3%), thời gian typeset không tăng quá 3%.
- **License sạch:** nếu kế thừa tập từ phổ thông từ Lilybeta (`app/core/vi_words.py`, MIT), đính kèm nguyên văn thông báo bản quyền MIT tương ứng.
- **Rollback độc lập:** chỉ chạm `manga_ai/layout_plan.py`, `scripts/core.jsxinc` và file test P4-A; tắt/hoàn tác bằng `git revert <P4A_SHA>` mà không ảnh hưởng layer đã lưu hay override của editor.

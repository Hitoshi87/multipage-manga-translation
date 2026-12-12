# MMT V5 — Báo cáo triển khai, Điều tra Root Cause & Benchmark A/B + Held-Out P4-A (Vietnamese Typesetting Quality)

- **Ngày cập nhật:** 2026-12-10
- **Local Commit SHA (chưa push remote):** `52ff22c1f33791698fe1bda208de8c99b07209ff` (`52ff22c` — chỉ stage đúng 3 file P4-A: `manga_ai/layout_plan.py`, `scripts/core.jsxinc`, `tests/test_p4a_vi_typesetting.py`; bảo toàn H0, P1, P2-A/B, P2 Pilot, P7, P3, `prompts.py`, `qa.py` và toàn bộ dữ liệu production)
- **Baseline trước P4-A:** `main@ef5e963a7b278b44a138c4b301e8539db39325b3`
- **Phần cứng & phần mềm benchmark:** Mac mini M4 16 GB, Adobe Photoshop 2025 (`26.11.7`), font thật theo từng role (`MTOAstroCity-Regular`, `000SamaritanTB`, `MTOJamai`), Python 3.12 (`.venv`), Node.js v24.
- **Chi phí API:** 0 request mạng / 0 API tốn phí.
- **Kỷ luật held-out:** Toàn bộ thiết kế, sensitivity analysis (`qualityScale = 0,80`) và xử lý root cause thực hiện trên tập phát triển Vol 35 (21 trang / 118 bóng). Tập held-out `tools/eval_pages.json` (15 trang / 112 bóng Vol 31/32/33) **chỉ được đánh giá một lần sau khi chốt hoàn toàn thuật toán và trọng số, không dùng để tinh chỉnh ngược lại**.
- **Trạng thái nghiệm thu:** **PASS WITH CONDITIONS** *(đã commit local độc lập `52ff22c`, chưa push remote)*

### Tóm tắt điều kiện & giới hạn nghiệm thu bắt buộc ghi nhận
1. **Tổng native placement thành công là `229 / 230`** (`118/118` dev + `111/112` held-out), **không phải `230/230`**. Ca thất bại duy nhất (`v31_052 B006`) là lỗi hình học **min-size chung** xảy ra giống hệt nhau ở cả A (baseline) và B (P4-A), được tách ghi nhận riêng.
2. **Không có regression mới** trên bất kỳ bóng nào baseline thành công (`only_A_succeeded = []` trên cả dev lẫn held-out) và **không còn lỗi `paragraphText` nào (`0 / 230`)**.
3. **Held-out giảm `45,61%` cờ lõi** (`57 → 31`), **không tuyên bố đạt ngưỡng 50% trên tập held-out** (ngưỡng tham khảo ≥50% chỉ đạt trên tập dev Vol 35 với `−52,08%`).
4. **Đánh đổi hình dạng khối chữ (`line_width_cv p50`):** tăng **`+10,62%`** ở dev (`0,1582 → 0,1750`; tương đương `+10,8%` khi làm tròn 3 chữ số `0,158 → 0,175`) và **`+16,91%`** ở held-out (`0,1679 → 0,1963`; tương đương `+16,7%` ở 3 chữ số `0,168 → 0,196`). Đây là **sự đánh đổi về độ đều chiều rộng dòng (răng cưa khối chữ) khi ưu tiên giữ cụm nghĩa tiếng Việt, cần editor thật đánh giá trực quan — chưa mặc định đây là lỗi**.
5. **Danh sách 7 bóng dev giảm cỡ chữ >5%** được giữ nguyên ở Mục 4 để editor đối chiếu trực tiếp.
6. **Chưa tuyên bố cải thiện thời gian sửa tay** vì chưa có phép đo chấm mù / biên tập thật từ editor.
7. **Chưa tuyên bố nhanh hơn đáng kể** vì chênh lệch thời gian (`−1,06%` dev / `+2,45%` held-out) nằm trong phạm vi dao động đo đơn lượt của Photoshop và chưa phải benchmark thời gian chuyên sâu (thuộc P4-B nếu sau này cần).

---

## 1. Điều tra Root Cause: 2 ca `006 B008`, `011 B009` & 14 ca `paragraphText` chung

Trước khi chỉnh trọng số hay thêm fallback che lỗi, toàn bộ 16 ca lỗi `paragraphText` ở vòng benchmark trước đã được instrument trực tiếp trên Adobe Photoshop 26.11.7 thật và đối chiếu với production log Vol 35 (`draft_run_e339e6a4774e4aa4983cebc3a760b17e.json` ghi **0 `layout_fallback`** trên 27 trang production). Kết quả phân tách rõ nguyên nhân:

| Nhóm lỗi vòng trước | Nguyên nhân gốc đã xác minh trên Photoshop 26.11.7 | Phân loại | Cách xử lý |
|---|---|---|---|
| **`006 B008`** *(1 ca)* | File sidecar `006.pdf.lettering.json` lưu trạng thái `options.font = 'MTOJamai'` (`fontRole = 'shout'`) của bóng **cuối cùng** (`B010`) trên trang 006. Harness vòng 1 không gọi `MTA.resolveTextRole(reg, text, null, opts.automatic)` cho từng bóng như `Photoshop_Typeset.jsx:809–810`, nên vô tình dàn bóng `dialogue` `006 B008` bằng font `MTOJamai` quá rộng. | **100% lỗi benchmark harness** *(không phải lỗi P4-A)* | Cập nhật harness gọi `MTA.resolveTextRole` + `opts.fonts[role]` cho từng bóng khớp `Photoshop_Typeset.jsx`. Sau khi sửa: **`006 B008` đặt thành công 100%** ở cả A và B (`size = 49,55`, hết tách `om | sòm`, `hay | không`). |
| **`011 B009` + 13 ca chung** *(14/14 ca)* | Đo trực tiếp `before` vs `after` trong `paragraphText()` chứng minh **14/14 ca đều có `dw = ±1,00000000000023` đến `±1,00000000000068 px`** hoặc **`dh = 1,00000000000011` đến `1,00000000000045 px`** (cụ thể `011 B009`: `bw=377, bh=272 → aw=378, ah=272, dw=+1,00000000000023 px, dh=0 px`) — **0 ca đổi dòng hay ẩn chữ thật**. Xảy ra do: (1) harness vòng 1 không đặt `app.preferences.rulerUnits = Units.PIXELS` như `Photoshop_Typeset.jsx`, khiến `bounds(layer)[i].as('px')` quy đổi qua inch/cm ở 300 DPI phát sinh nhiễu float IEEE-754 `~4e-13 px` đẩy `1 px` thành `1,00000000000023 > 1`; và (2) `scripts/core.jsxinc:881–882` kiểm tra cứng `> 1` không có epsilon float. | **Lỗi harness + điểm mong manh thật của `paragraphText` production** | (1) Harness đặt & khôi phục `app.preferences.rulerUnits = Units.PIXELS`; (2) Nới dung sai float trong `scripts/core.jsxinc` `paragraphText()` từ `> 1` sang **`> 1.01`** (vẫn giữ nguyên ngưỡng nguyên 1 px và chặn mọi ca reflow thật `dw = 5 px`, `dh = 40 px`, đã có regression test `test_paragraph_text_float_dust_tolerance_and_real_reflow_rejection`). |
| **Fallback P4-A → baseline** | Sau khi xử lý đúng 2 nguyên nhân gốc trên, tổng native placement thành công trên cả hai tập là **`229 / 230`** (`118/118` dev + `111/112` held-out; 1 ca chung `v31_052 B006` không vừa cỡ tối thiểu ở cả A & B), **0 lỗi `paragraphText` (`0/230`)** và **0 ca thất bại mới ở B trên bóng mà A thành công** (`only_A_succeeded = []`, `fallback_rate = 0,0%`). Không cần thêm lớp fallback che lỗi làm phình complexity; đường hồi phục hiện hữu của `Photoshop_Typeset.jsx` được bảo toàn nguyên vẹn. | Không phát sinh regression | Xác minh `only_A_succeeded = []` và `0` lỗi `paragraphText` trên toàn bộ 230 bóng. |

---

## 2. Audit 4 ca giảm cỡ chữ >5% (đặc biệt `005 B002`), Bảo vệ mềm lồi & Tối ưu ES3

**Giữ nguyên hoàn toàn `qualityScale = 0,80` và 6 trọng số ngữ nghĩa cơ sở (`clause=0,15, func=0,50, compound=0,60, name=0,60, num_unit=0,60, particle=0,65`)** từ sensitivity analysis `W2b_s0.80`; chỉ khắc phục hai lỗi công thức toán học nội tại và một nút thắt tốc độ ES3:

1. **Tách trùng phạt tiểu từ cuối câu (`FINAL_PARTICLES`):**
   - Trong bản P4-A đầu tiên, khi một tiểu từ ngắn `≤ 3` ký tự như `nữa.` rơi dòng cuối, `wrap_scored` cộng `+0,65` (`w_part`) ở biên trước `nữa.` **VÀ** cộng thêm `+0,50` (phạt dòng 1 từ `≤ 3` ký tự) ở dòng chứa `nữa.` = **+1,15** (gần gấp đôi phạt tách từ ghép `0,60`), khiến `005 B002` chọn phương án 3 dòng `53,24 px` tách `ăn | vạ` thay vì 4 dòng `58,93 px` giữ `ăn vạ`!
   - **Sửa thuần toán học:** `next_orphan = 0.5 if len(_bare(right)) <= 3 else 0.08; sem += max(0.0, w_part - next_orphan)` trong cả `manga_ai/layout_plan.py` và `scripts/core.jsxinc`, đảm bảo mọi tiểu từ cuối câu rơi lẻ chịu đúng tổng phạt đồng nhất `w_part = 0,65`.
2. **Cơ chế bảo vệ cỡ chữ mềm dạng lồi (không dùng ngưỡng cứng, không hardcode Vol 35):**
   - Thay phạt giảm cỡ tuyến tính `1.2 * drop` bằng đường cong lồi trơn **`1.2 * drop + 6.0 * drop * drop`** tại cả vòng `SMOOTHING` của `planLayout` và `selectionScore` của `layoutCandidates` (đồng bộ Python ↔ JSX).
   - Ở mức giảm nhỏ (`drop = 3%`): chỉ thêm `+0,0054` (cho phép tinh chỉnh tự nhiên). Ở mức giảm lớn (`drop = 10%`): thêm `+0,060` (tổng `+0,180` thay vì `+0,120`), chỉ chấp nhận hạ cỡ khi lợi ích ngữ nghĩa thực sự lớn (ví dụ cứu cùng lúc nhiều cụm từ/tên riêng hoặc giảm 8→6 dòng), chống đổi cỡ lấy cải thiện vụn vặt.
   - **Kết quả trực tiếp trên 4 ca audit cũ:**
     - **`005 B002`**: Hết giảm cỡ chữ hoàn toàn (**`58,93 → 58,93`, `0,00%`**) và giữ nguyên cụm **`ăn vạ`** (`Nào, / đừng / ăn vạ / nữa.`).
     - **`007 B004`** (`58,93 → 55,39`, −6,0%): Giữ nguyên cải thiện rõ rệt (sửa `quyết | định`, gọn 5→4 dòng).
     - **`015 B005`** (`58,93 → 55,39`, −6,0%): Giữ nguyên cải thiện rõ rệt (hết treo `bị`, cân 4 dòng).
     - **`019 B004`** (`58,93 → 53,62`, −9,0%): Giữ nguyên cải thiện rõ rệt (sửa `điện | thoại`, gọn 5→4 dòng).
3. **Đưa tiền tính toán ngữ nghĩa bất biến ra khỏi vòng lặp DP (`prepareWrapContext` trong `scripts/core.jsxinc`):**
   - Khi đo sạch trên 4 trang nặng (`011, 016, 019, 027`), phát hiện ExtendScript (ES3 thông dịch không có JIT) tốn thêm `+15,3%` thời gian do chạy lại regex chuẩn hóa tiếng Việt và tra từ ghép lặp đi lặp lại trong vòng `solve()` trên cùng một lời thoại.
   - Gom toàn bộ bất biến theo ranh giới từ vào `prepareWrapContext()` tính **đúng 1 lần/bóng** (tương đương toán học 100%, `0` thay đổi điểm số/ngắt dòng/parity): thời gian 4 trang nặng giảm ngay từ `+15,3%` xuống **`−3,51%`**, đưa toàn bộ 21 trang Vol 35 về **`−1,06%`**.

---

## 3. Phạm vi thay đổi (3 file P4-A) & Tuân thủ giấy phép MIT

| File | Diff | Thay đổi chính |
|---|---:|---|
| [manga_ai/layout_plan.py](../../manga_ai/layout_plan.py) | `+397 / -?` (`661+ / 105-` tổng 2 file code) | Kiến trúc 3 tầng (**Hard / Semantic / Visual**), `SEMANTIC_WEIGHTS` (`W2b_s0.80`), `FUNCTION_WORDS`, `FINAL_PARTICLES` (không cộng trùng phạt orphan), `TITLE_WORDS`, `UNIT_WORDS`, `ORDINAL_HEADS`, `NUM_WORDS`, lõi `VI_COMPOUNDS` phổ thông đa thể loại, `is_vi_reduplication()` có hài hòa thanh điệu bằng/trắc, `_to_vi_nfc_lower()` tương thích ES3, `source_paragraphs` nhận diện tên riêng trước uppercase, bảo vệ cỡ chữ mềm lồi `1.2*drop + 6*drop^2`. |
| [scripts/core.jsxinc](../../scripts/core.jsxinc) | Mirror 1-to-1 thuần ES3 | `prepareWrapContext()` + `wrapScored()` + bảo vệ cỡ chữ mềm lồi + truyền `preUpperText` qua `sourceParagraphs` + dung sai float `> 1.01` trong `paragraphText()`. Giữ nguyên `placedLinesFit`, `pageSizeCap`, `lineCount` override, `metricKey` cache và native `LayerKind.TEXT`. |
| [tests/test_p4a_vi_typesetting.py](../../tests/test_p4a_vi_typesetting.py) | `335` dòng mới | **9 bộ test** regression & parity Python ↔ ES3/JS (gồm cả test tách trùng `FINAL_PARTICLES`, bảo vệ cỡ chữ mềm lồi, và test `paragraphText` chấp nhận nhiễu float `1,00000000000045 px` đồng thời từ chối reflow thật `dw=5 px` / `dh=40 px`). |

- **Attribution & License (MIT):** Một phần danh sách từ ghép tiếng Việt phổ thông đa thể loại kế thừa/điều chỉnh từ `surinatheworld/lilybeta` (`app/core/vi_words.py`, commit `3f75b9b`), **MIT License — Copyright (c) 2026 surinatheworld**. Thông báo bản quyền và giấy phép MIT đầy đủ nằm ở phần đầu của cả `manga_ai/layout_plan.py` và `scripts/core.jsxinc`.

---

## 4. Benchmark A/B cuối cùng trên Adobe Photoshop 26.11.7 thật — Tập phát triển Vol 35 (21 trang / 118 bóng)

Chạy `MTA.addBubbleText()` thật với `Units.PIXELS` + `MTA.resolveTextRole` khớp production `Photoshop_Typeset.jsx`, so sánh trực tiếp **A (`git show ef5e963:scripts/core.jsxinc`)** và **B (`scripts/core.jsxinc` P4-A)** trên tập thành công chung (**`A ∩ B = 118/118`** — loại bỏ hoàn toàn selection bias):

| Nhóm chỉ số (Đo trên Adobe Photoshop 26.11.7 thật — 118 bóng dev) | A (Baseline `ef5e963`) | B (P4-A chốt) | Chênh lệch | Mục tiêu tham khảo |
|---|---:|---:|---:|---|
| **Tỷ lệ đặt thành công (`success rate`)** | **118 / 118 (100,0%)** | **118 / 118 (100,0%)** | **0 lỗi mới** | 0 regression trên bóng A đạt |
| **Lỗi native placement (`errors`) / `only_A_succeeded`** | `0` | `0` / `[]` | **0** | 0 |
| **Tỷ lệ fallback (`fallback rate`) / Overflow** | `0,0%` / `0` | `0,0%` / `0` | **0** | 0 overflow |
| **Native `LayerKind.TEXT` editable (118/118 bóng + 7/7 PDF mở lại)** | 100% PASS | **100% PASS** *(005/006/007/008/011/019/027)* | Bảo toàn tuyệt đối | 100% editable |
| **Python ↔ JSX parity (118/118 bóng)** | — | **118 / 118 (100,0%)** | 0 sai lệch | 100% parity |
| **Cờ ngắt cụm tự động lõi (`compound + func`)** *(tách khỏi chấm tay editor)* | **48** *(30 + 18)* | **23** *(14 + 9)* | **−52,08%** | Giảm ≥ 50% |
| — Tách từ ghép / từ láy *(cờ tự động)* | 30 | 14 | −53,3% | — |
| — Hư từ treo cuối dòng *(cờ tự động)* | 18 | 9 | −50,0% | — |
| — Tách tên riêng / danh xưng *(cờ tự động)* | 8 | 5 | −37,5% | — |
| — Bỏ lỡ ranh giới dấu câu kế cận *(cờ tự động)* | 18 | 12 | −33,3% | — |
| — Tiểu từ cuối câu rơi lẻ *(cờ tự động)* | 8 | 9 | +1 *(báo cáo thẳng)* | — |
| **Chỉ số cấu trúc độc lập (không phụ thuộc semantic scorer):** | | | | |
| — Cỡ chữ `p50` / `p10` / `mean` (px) | `58,929` / `48,549` / `56,138` | **`58,929` / `48,301` / `56,006`** | **`0,00%`** / `−0,51%` / `−0,24%` | `p50` giảm ≤ 3% |
| — Số ca `sizeException` | 11 | **11** | **0** | Không tăng |
| — Mật độ phủ bóng `fill p50` / `fill p10` | `0,3847` / `0,0828` | **`0,3847` / `0,0828`** | **`0,00%`** | Ổn định |
| — Số dòng trung bình (`avg_lines`) / phân bố đổi dòng | `3,576` | **`3,551`** *(`-2`: 2, `-1`: 5, `0`: 105, `+1`: 6)* | Gọn hơn nhẹ | — |
| — Hệ số đều độ rộng dòng `line_width_cv p50` / `min/max p50` | `0,1582` / `0,6667` | `0,1750` / `0,6340` | **`+10,62%` (~`+10,8%` ở 3 chữ số)** — đánh đổi hình dạng khối chữ cần editor đánh giá, chưa mặc định là lỗi | — |
| — Số bóng dòng cuối 1 từ *(không đồng nhất với lỗi)* | 22 | 24 | +2 | — |
| **Thời gian typeset 21 trang (Photoshop thật, CPU sạch)** | **154,70 s** *(p50 trang `6,91 s`)* | **153,06 s** *(p50 trang `7,00 s`)* | **−1,06%** *(dao động đo, chưa tuyên bố nhanh hơn đáng kể)* | Tăng ≤ 5% |
| **Số bóng cải thiện / giảm trên cờ tự động** | — | **23 cải thiện / 1 giảm** *(xem phân tích bên dưới)* | — | — |
| **Số bóng giảm cỡ >5% trên tập dev** | — | **7 bóng** *(đều sửa lỗi nặng; `005 B002` đã hết)* | — | — |
| **Thời gian sửa tay & lỗi xác nhận bởi editor thật** | Chưa đo | **Chưa đo** *(chờ editor chấm mù)* | — | Không giả lập |

### Ảnh đối chiếu trực quan từ Adobe Photoshop 26.11.7 thật (đã áp clean overlay)
Bản render A (trái) vs B (phải) cho 6 vùng trọng điểm (**`027 B004`, `008 B002`, `005 B002`, `006 B008`, `011 B009`, `019 B006`**) — sử dụng bằng chứng thị giác độc lập thay vì chỉ dựa vào bộ chấm tự động:
- p4a_photoshop_ab_comparison.png (cục bộ)

*(Xác minh trực quan trên ảnh: `027 B004` giữ trọn `NGHỊ SĨ FUJIWARA` và `ĐỂ PHỤC VỤ`; `008 B002` sửa liền 3 cụm `TAI NẠN`, `ĐÃ ĐƯỢC`, `ĐỊA PHƯƠNG` ở cùng cỡ `58,93`; `005 B002` giữ nguyên `ĂN VẠ` ở cỡ đầy đủ `58,93`; `006 B008` đặt đầy đủ không còn lỗi trống và giữ trọn `ĐANG KHÓC LÓC / OM SÒM NHƯ THẾ NÀY`; `011 B009` đặt đầy đủ cân 4 dòng; `019 B006` rút từ 8 dòng chật xuống 6 dòng thoáng, hết tách `BÀ | OUCHI`, `CHỮA | KHỎI`, `NẾU`, `NÊN`.)*

### Báo cáo thẳng thắn các ca đánh đổi trên tập dev
1. **1 ca cờ tự động tăng (`023 B002`):** `size_a = 48,95 → size_b = 57,59` (**+17,6% cỡ chữ**). Do bảo vệ mềm lồi từ chối hạ 15% cỡ chữ xuống `48,95`, B giữ cỡ `57,59` (6 dòng: `Ông ấy / từng là / vận động / viên điền / kinh ngày / xưa ạ.`) thay vì A (`48,95`, 5 dòng: `Ông ấy / từng là vận / động viên / điền kinh / ngày xưa ạ.`). Đổi lại cỡ chữ dễ đọc hơn hẳn, nhưng tách `là | vận` và `ngày | xưa`.
2. **7 ca giảm cỡ >5% trên 118 bóng dev (0 ca vô nghĩa, `005 B002` đã hết):**
   - `006 B008` (`56,58 → 49,55`, −12,43%): cứu 4 lỗi cùng lúc (`om | sòm`, `hay | không`, `nhưng | cố`, `trẻ | đang`).
   - `007 B004` (`58,93 → 55,39`, −6,00%): sửa `quyết | định`, gọn 5→4 dòng.
   - `011 B006` (`54,89 → 48,30`, −12,00%): sửa `Học | hành`, gọn 6→5 dòng.
   - `015 B005` (`58,93 → 55,39`, −6,00%): hết treo `bị`, cân 4 dòng.
   - `019 B004` (`58,93 → 53,62`, −9,00%): sửa `điện | thoại`, gọn 5→4 dòng.
   - `019 B006` (`57,25 → 50,83`, −11,21%): cứu 4 lỗi (`bà | Ouchi`, `chữa | khỏi`, `nếu`, `nên`), gọn 8→6 dòng.
   - `021 B005` (`55,39 → 50,02`, −9,71%): sửa `Thấy | chưa`, gọn 3→2 dòng (`Thấy chưa, / ta bảo mà...`).

---

## 5. Đánh giá Held-Out sau khi chốt thuật toán (15 trang / 112 bóng Vol 31–33 — KHÔNG tinh chỉnh lại)

Sau khi đóng băng hoàn toàn mã nguồn và trọng số ở mục 4, tiến hành đánh giá 1 lần duy nhất trên bản sao cô lập 15 trang held-out trong `tools/eval_pages.json` (`Vol 31`: 3 trang / 29 bóng; `Vol 32`: 5 trang / 24 bóng; `Vol 33`: 7 trang / 59 bóng) bằng Adobe Photoshop 26.11.7 thật:

| Chỉ số trên tập Held-Out (`tools/eval_pages.json` — 112 bóng chưa từng thấy) | A (Baseline `ef5e963`) | B (P4-A đóng băng) | Chênh lệch |
|---|---:|---:|---:|
| **Tỷ lệ đặt thành công (`success rate`)** | **111 / 112 (99,11%)** | **111 / 112 (99,11%)** | **0 lỗi mới** *(1 ca chung `v31_052 B006` không vừa cỡ tối thiểu ở cả A & B)* |
| **Lỗi mới trên bóng A đạt (`only_A_succeeded`) / lỗi `paragraphText`** | `0` | **`0` / `0`** | **0 regression** |
| **Tập thành công chung (`A ∩ B`) / Native `LayerKind.TEXT`** | `111` | **`111` (100% editable)** | Bảo toàn tuyệt đối |
| **Cờ ngắt cụm lõi (`compound + func`)** | **57** *(24 + 33)* | **31** *(13 + 18)* | **−45,61%** *(không tuyên bố đạt ngưỡng 50% trên held-out)* |
| — Tách từ ghép / từ láy | 24 | 13 | −45,8% |
| — Hư từ treo cuối dòng | 33 | 18 | −45,5% |
| — Tách tên riêng / danh xưng | 5 | 3 | −40,0% |
| — Bỏ lỡ ranh giới dấu câu | 27 | 21 | −22,2% |
| — Tiểu từ cuối câu / Số-đơn vị | 3 / 1 | 3 / 1 | 0 / 0 |
| **Cỡ chữ `p50` / `p10` / `mean` (px)** | `53,571` / `45,834` / `53,360` | **`53,571` / `45,834` / `53,514`** | **`0,00%` / `0,00%` / `+0,29%`** |
| **Số ca `sizeException` / Số bóng giảm cỡ >5%** | `14` / — | **`14` / `0`** | **0 tăng / 0 bóng giảm >5%** |
| **Mật độ phủ bóng `fill p50` / `avg_lines` / `line_width_cv p50`** | `0,3626` / `3,541` / `0,1679` | `0,3636` / `3,631` / `0,1963` | `line_width_cv p50` tăng **`+16,91%` (~`+16,7%` ở 3 chữ số)** — đánh đổi hình dạng khối chữ cần editor đánh giá, chưa mặc định là lỗi |
| **Số bóng cải thiện / giảm trên cờ tự động** | — | **21 cải thiện / 0 giảm** | **0 ca giảm chất lượng** |
| **Thời gian typeset 15 trang held-out (Photoshop thật)** | **150,57 s** | **154,26 s** | **+2,45%** *(đạt ≤ +5%, chưa tuyên bố nhanh hơn đáng kể)* |
| **Toàn vẹn 3 file project production Vol 31/32/33** | — | **SHA-256 nguyên vẹn 3/3** | 100% read-only |

*(Ghi nhận riêng ca thất bại chung `v31_052 B006`: lỗi hình học `"B006: bản dịch không vừa cỡ nhỏ nhất. Rút gọn hoặc sửa mapping/cỡ chữ."` xuất hiện giống hệt nhau ở cả Baseline `ef5e963` lẫn P4-A đóng băng. Do đó tổng số bóng native placement thành công của toàn đợt đo là **229/230** (`118/118` dev + `111/112` held-out), với **0 regression mới** và **0 lỗi `paragraphText`**.)*

---

## 6. Toàn bộ Regression Tests & Toàn vẹn hệ thống

- **598 / 598 Python tests PASS** (`9,22 s`), gồm 9 bộ test mới trong `tests/test_p4a_vi_typesetting.py` và `tests/test_layout_plan_parity.py`.
- **34 / 34 JS tests PASS** (chạy đầy đủ toàn bộ `tests/test_*.js`).
- **Bảo toàn tuyệt đối hệ thống & thay đổi local ngoài phạm vi:**
  - `manga_ai/translation/prompts.py`: giữ nguyên SHA `11f5256f71fbbcd7728ea76ab246c7ca464ac586`.
  - `manga_ai/translation/qa.py`: giữ nguyên SHA `e1c7d43e2379c73a250f4a626244a35012c46a9e`.
  - Production Vol 35 `project_e1732ead21249f9f.json`: SHA-256 nguyên vẹn `61215f69c767626f2934e375d3dec252e6677f7937498a83a2640b4c473908b2`.
  - Sandbox **P2 Pilot** (`work/p2_pilot_25_sandbox/`): giữ nguyên trạng 0 quyết định giả lập.
  - Photoshop 26.11.7 sau kiểm thử: `0` tài liệu mở thừa.

---

## 7. Lưu trữ Harness, Dữ liệu Benchmark & Hướng dẫn tái lập phép đo

Toàn bộ script harness và dữ liệu JSON/ảnh benchmark được giữ nguyên trong thư mục artifact/scratch (tách biệt hoàn toàn khỏi cây source production):

- **Dev A/B Harness (Vol 35 — 21 trang / 118 bóng):** `work/research-local/scratch/run_p4a_ab.py`
- **Dev A/B JSON Report:** `work/research-local/scratch/p4a_benchmark_v2/p4a_ab_report.json`
- **Held-Out Harness (Vol 31/32/33 — 15 trang / 112 bóng từ `tools/eval_pages.json`):** `work/research-local/scratch/run_p4a_heldout.py`
- **Held-Out JSON Report:** `work/research-local/scratch/p4a_heldout_eval/p4a_heldout_report.json`
- **Ảnh đối chiếu A/B sạch (Photoshop 26.11.7 thật):** p4a_photoshop_ab_comparison.png (cục bộ)

### Lệnh tái lập (chạy ở trạng thái CPU rảnh, mở sẵn Adobe Photoshop 2025 `26.11.7`, 0 tài liệu đang mở, không sửa dữ liệu production):
```bash
# 1. Regression & parity tests (Python + Node.js)
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
for f in tests/test_*.js; do node "$f" >/dev/null || exit 1; done

# 2. Tái lập Dev A/B trên bản sao cô lập Vol 35 (baseline ef5e963 vs HEAD 52ff22c)
.venv/bin/python work/research-local/scratch/run_p4a_ab.py

# 3. Tái lập Held-Out trên bản sao cô lập Vol 31/32/33 (CHỈ đọc kết quả, không dùng để tinh chỉnh)
.venv/bin/python work/research-local/scratch/run_p4a_heldout.py
```

---

## 8. Phương án Rollback độc lập (chỉ hoàn tác P4-A)

- **Hoàn tác commit local độc lập P4-A (`52ff22c1f33791698fe1bda208de8c99b07209ff`), bảo toàn tuyệt đối `H0`, `P1`, `P2-A/B`, `P2 Pilot`, `P7`, `P3`, `prompts.py`, `qa.py` và production data:**
  ```bash
  git revert 52ff22c1f33791698fe1bda208de8c99b07209ff
  ```
- *(Chỉ hoàn tác 3 file `manga_ai/layout_plan.py`, `scripts/core.jsxinc`, `tests/test_p4a_vi_typesetting.py`; không dùng `git reset --hard` hay lệnh xóa thay đổi local ngoài phạm vi.)*

# Hướng dẫn sử dụng tối ưu & khai thác tối đa sức mạnh MMT (V7)

Tài liệu này tổng hợp **cấu hình đề xuất, quy trình chuẩn cho tập dài (180–220 trang) và khuôn mẫu văn phong dịch thuật** cho Multipage Manga Translation (MMT V7) hướng tới 4 mục tiêu: **nhận diện bóng sạch, giảm bóng phải clean tay, dàn chữ dáng kim cương/oval ôm khít bóng và bản dịch tiếng Việt tự nhiên**.

> **Lưu ý phạm vi kiểm chứng:** Các mốc thời gian/tỷ lệ dưới đây là **kết quả tham khảo từ các phép đo cục bộ** (xem thêm `docs/implementation/P7_BENCHMARK_REPORT.md`), **chưa** phải benchmark xác nhận trọn gói từ ảnh gốc tới bản biên tập cuối trên toàn bộ một tập. Trước khi phân phối bản cài kèm model ra bên ngoài (ngoài mục đích nội bộ), cần xử lý mục giấy phép `balloon.onnx` trong `docs/implementation/LICENSE_RESOLUTION_REPORT.md`.

---

## 1. Mở khóa 100% sức mạnh AI tại máy (chỉ làm 1 lần)

Ngoài bộ cài mặc định (`auto`), để bật trọn bộ nhận diện độ phân giải cao **Koharu HighRes 1920**, bảo vệ khuôn mặt nhân vật (**AnimeHeads v3**), **Story RAG ngữ nghĩa (Multilingual-E5 + FTS5)** và thứ tự đọc **MAGI**, hãy chạy lần lượt trong thư mục gốc dự án:

```sh
# 1. Cài môi trường chuẩn + bộ model tự động (macOS)
bash setup_macos.command --install

# Windows dùng: setup_windows.cmd --install

# 2. Cài thêm Koharu HighRes 1920 (nhận diện bóng nhỏ/sát mép, trích biên sạch room_shape & chạy MPS trên Mac)
.venv/bin/python scripts/setup_koharu_highres.py

# 3. Tải trọn bộ model hỗ trợ nâng cao (bảo vệ đầu/mặt nhân vật, E5 RAG, MAGI tùy chọn)
.venv/bin/python manga_typesetter.py download-models --profile all

# 4. Kiểm tra sức khỏe toàn hệ thống trước khi chạy tập lớn
.venv/bin/python manga_typesetter.py doctor --profile auto --verify-models
```

- **Font chữ:** Cài bộ font comic tiếng Việt bạn dùng cho 3 vai (**Thoại thường**, **Ô vuông / dẫn chuyện**, **Hét**) vào hệ điều hành trước khi mở Photoshop.
- **Phần cứng (`Tăng tốc`):** Luôn để **`Tự động (Auto)`**. Hệ thống tự bật **CoreML + MPS** trên Apple Silicon (M1–M4) hoặc **CUDA** trên card NVIDIA, đồng thời `worker_daemon` tự giải phóng model theo từng chặng để giữ RAM nền dưới ~2 GiB.

---

## 2. Chọn cấu hình "Điểm ngọt" (Sweet Spot) mạnh & hiệu quả nhất

MMT V7 cung cấp 3 Preset nhanh (**`fast` — Nhanh**, **`balanced` — Cân bằng**, **`quality` — Chất lượng tối đa**) ở tab **1. Nguồn & nhận diện**, hoặc qua CLI (`--preset`). Mặc định khuyến nghị là **`balanced`** (với manga Nhật dọc `jpn_vert`, `psm=5`).

- **Lối vào CLI `scan` không truyền `--preset`:** giữ mặc định nhẹ không cần tải weights AI (`opencv` / `standard` / `eng` / `psm=11`). Với manga Nhật, luôn truyền `--preset balanced` (hoặc `--lang jpn_vert --psm 5`). Trước khi chạy, CLI luôn in cấu hình thực tế sẽ dùng.
- **Lối vào `Photoshop_Typeset.jsx`:** mở ở tab **Tự động (khuyên dùng)** với chế độ dịch mặc định **`Cân bằng` (`target_crop`)**, tự nâng mức quét lên **`Koharu HighRes 1920`** khi máy đã cài sẵn model, ưu tiên engine **`1107 → art_draft → baseline`** và để trống ô **Tên model** ở lần đầu (lần sau tự nhớ). Ở tab 1 có thể chọn `Preset:` để áp đồng bộ detector/detail/layout/engine/accel và các khóa dịch thuật (nếu thiếu model, UI giữ fallback và ghi rõ thông báo).
- **Ảnh JPEG/PNG xám (`mode='L'`):** đường quét lô Python (`volume_scan`) giải mã trực tiếp cả ảnh `RGB` và `Grayscale ('L')` không xoay EXIF (qua Pillow → RGB, không qua phép đổi gamma working-space của Photoshop). Ảnh `CMYK` và JPEG có EXIF xoay (`orientation ≠ 1`) vẫn đi qua snapshot Photoshop. Tiến trình `koharu_worker` tự giải phóng ngay sau `scan_and_ocr_batch` / `with_scan_ahead` (và có idle timeout 45 giây) để không chiếm RAM sang chặng clean/xuất.

| Preset / Thành phần | `fast` (Nhanh) | `balanced` (Cân bằng — khuyên dùng) | `quality` (Chất lượng tối đa) | Ghi chú kỹ thuật |
| :--- | :--- | :--- | :--- | :--- |
| **OCR & PSM** | `jpn_vert` (`psm=5`) | `jpn_vert` (`psm=5`) | `jpn_vert` (`psm=5`) | Trong luồng dịch tự động có thêm Baberu OCR + định tuyến Visual OCR theo `max_token_cost`. |
| **Detector / Layout / Detail** | `ai` / `koharu` / `standard` | `ai` / `koharu` / `koharu_highres` | `ai` / `koharu` / `koharu_highres` | `koharu_highres` (1920) bắt chữ nhỏ, lọc bóng ma trên mặt và sinh `room_shape` sạch cho dàn chữ kim cương. |
| **Engine xoá chữ (`Clean`)** | `baseline` | **`1107`** (`1107-shadow-0.5`) | **`art_draft`** (`art-draft-0.1`) | `1107` cần `animeheadsv3.onnx` (`download-models --profile 1107` hoặc `all`). Bóng đã vẽ pixel ở `1107` (hoặc cắt mép mờ `review_ids`) giữ **hiện** chữ Việt kèm nhãn `[CẦN DUYỆT CLEAN]`; chỉ ẩn `[CẦN CLEAN — CHỮ ẨN]` ở vùng bị guard (`1107_HIGHRES_PROTECTED`/`1107_ROLE_GUARD_*`), vùng chưa vẽ pixel hoặc `ink_clipped_ids`. `art_draft` dùng khi nhiều chữ đè lên screentone phức tạp (nháp cần rà ảnh sau clean). |
| **Chế độ ảnh gửi Dịch** | `off` | `target_crop` | `page` | `target_crop` gửi ảnh crop cận vùng thoại; `page` gửi cả trang để nhìn toàn cảnh hành động/vai. |
| **Cỡ nhóm / Ngữ cảnh / Max chars** | `25` / `6` / `24000` | `20` / `8` / `36000` | `15` / `12` / `48000` | Dùng `translate --preset <tên> --estimate-only` để mô phỏng tạm trong bộ nhớ mà không sửa file project. |
| **Kiểm tra sau dịch & RAG** | Tắt | Bật `dialogue_review` | Bật `dialogue_review` + `context_qa` + `story_mode=semantic` | `dialogue_review` gọi thêm 1 lượt biên tập ngữ cảnh sau mỗi nhóm. |
| **Tốc độ & RAM (tham khảo Mac M-series)** | Nhanh nhất | Phụ thuộc ảnh/máy *(đỉnh RAM Photoshop thấp nhờ recycle theo lô)* | Chậm hơn do ảnh `page` & `art_draft` | Trên phép thử P7, một đoạn chuyển cửa sổ giảm từ `26,37s → 24,01s` (API phát lại). Hãy tự đo thời gian thực và số phút sửa tay/trang trên 20–30 trang mẫu của bộ truyện bạn đang làm. |

---

## 3. Bí quyết thiết lập "Văn phong / Xưng hô" cho bản dịch tự nhiên

Chất lượng bản dịch phụ thuộc rất lớn vào hồ sơ bộ truyện. Trước khi dịch tập đầu tiên của một bộ, tại tab **Tự động**, nhập đúng **`Tên bộ truyện`** (giữ y hệt tên này cho mọi tập sau), bấm **`Văn phong / xưng hô`** và điền theo khuôn mẫu thực chiến dưới đây:

### Khuôn mẫu Copy-Paste chuẩn cho hộp thoại `Văn phong / xưng hô`

1. **Bối cảnh đã biết (`general_prompt`):**
   ```text
   Manga ẩm thực / đời thường Nhật Bản thập niên 1980–1990. Nhân vật chính là đầu bếp tự do độc lập, thường được thuê giải cứu các nhà hàng hoặc sự kiện ẩm thực gặp khủng hoảng. Không suy diễn tình tiết chưa xuất hiện.
   ```
2. **Văn phong tiếng Việt (`style_prompt`):**
   ```text
   Khẩu ngữ tiếng Việt tự nhiên, gãy gọn, giàu nhịp điệu đối thoại truyện tranh, thoát cấu trúc câu tiếng Nhật nhưng sát nghĩa gốc.
   - Giọng nhân vật chính: điềm đạm, tự tôn cao, kiệm lời, sắc sảo; khi mời khách dùng món nói ngang hàng lịch sự ("Ông/Bà nếm thử một miếng xem sao?"), tuyệt đối không dùng giọng bồi bàn hiện đại ("Quý khách dùng thử nhé ạ").
   - Quy tắc kính ngữ: khi bỏ hậu tố -san/-sensei/-sama/-kun, nếu câu gốc dùng thể lịch sự (です/ます) hoặc kính ngữ thì bắt buộc đặt danh xưng tiếng Việt phù hợp trước tên riêng ("anh...", "ông...", "bà...", "bác sĩ...", "thầy...") khớp với đại từ trong câu; không gọi trống không tên riêng ở đầu câu.
   - Thuật ngữ chuyên môn/ẩm thực: giữ chuẩn tên món Âu–Nhật và đặc sản vùng miền (ví dụ: cơm pilaf kiểu Ý, cá áp chảo poêlé, súp cá tuyết Jappa-jiru), không giản lược mất tên món.
   ```
3. **Quy tắc xưng hô theo chiều người nói → người nghe (`address_policy`):**
   *(Chỉ ghi những cặp đã xác nhận, ghi đủ cả 2 chiều)*
   ```text
   Ajisawa nói với khách hàng lớn tuổi: Ajisawa xưng "tôi", gọi đối phương là "ông" hoặc "bà".
   Phụ bếp trẻ / người quen trẻ nói với Ajisawa: xưng "tôi" hoặc "em", gọi Ajisawa là "anh Ajisawa".
   Chủ tịch lớn tuổi quát cấp dưới / con cháu: xưng "ta", gọi đám con cháu là "lũ bay" / "các ngươi".
   ```
4. **Tên nhân vật / thuật ngữ đã chốt (`glossary`):**
   ```text
   味沢匠 → Ajisawa Takumi
   味沢 → Ajisawa
   希望の里 → Làng Hy Vọng
   チーフ・ディレクター → Tổng đạo diễn
   ```
5. **Tick chọn:** `[x] Kiểm tra nghĩa, văn phong và xưng hô sau mỗi nhóm (1 lượt API kiểm tra)`.

---

## 4. Thiết lập Font & Dàn chữ dáng Kim Cương ôm khít bóng thoại

Chuyển sang tab **`3. Typeset & xuất`** để khóa thông số chữ đẹp nhất cho toàn bộ truyện (chỉ cần chỉnh 1 lần rồi bấm **`Lưu font & cỡ`**):

1. **Phân 3 font theo vai chữ** và bật **`Tự chọn font theo khung/câu`**:
   - **Thoại thường (`dialogue`):** Font comic tròn đều, dễ đọc, dấu tiếng Việt gọn (ví dụ Astro City / Pangolin / Mali).
   - **Ô vuông / dẫn chuyện (`box`):** Font không chân hoặc serif đứng đắn cho khung lời dẫn.
   - **Hét (`shout`):** Font nét đậm mạnh cho câu cảm thán `!!` / bóng răng cưa.
   - *(Nâng cao)* Nếu nhóm dịch đã có sẵn bộ style từ **TypeR**, bấm **`Tạo / sửa / nhập TypeR`** để nhập trực tiếp file `.json` của TypeR (hỗ trợ tiền tố `*`, `#`, màu chữ, tracking và viền chữ ngoài).
2. **Chế độ cỡ chữ toàn truyện:** Chọn **`Đồng đều ±10%`**, đặt cỡ chuẩn **`18`** (trên khung chuẩn `1008×1440`; hệ thống tự nhân tỷ lệ chính xác lên `~54 px` cho trang scan `3000×4320`).
   - *Vì sao tối ưu nhất:* Giữ nhịp cỡ chữ đồng nhất từ trang 1 đến trang 200, câu ngắn 2 chữ không bị phóng to kềnh càng, trong khi thuật toán xếp chữ V7 tự động thu thon dòng đầu/cuối theo đường cong elip (`room_shape`) tạo **dáng kim cương/oval** chuẩn truyện tranh xuất bản và không ngắt rời từ ghép tiếng Việt.
3. **Giãn dòng:** Bật **`Giãn dòng tự động`** (tự tính theo chiều cao dấu tiếng Việt thật của từng font như `Ấ`, `Ữ`, `ộ` để các dòng không bao giờ chạm dấu).
4. **Định dạng & Màu xuất:**
   - Khi đang làm/biên tập: Chọn **`Photoshop PDF · Giữ layer`** (hoặc bật thêm **`PSD`**), màu **`Giữ nguyên như ảnh gốc (khuyên dùng)`** (ảnh truyện xám giữ nguyên kênh Grayscale giúp nhẹ file và nét mực đanh nhất).

---

## 5. Quy trình 3 bước chạy trọn Tập truyện dài (180–220 trang) an toàn tuyệt đối

Sắp xếp thư mục bộ truyện theo cấu trúc gọn sạch để dễ nối `Series Memory` nhiều tập:

```text
Ten_Bo_Truyen/
├── Vol_01/
│   └── raw/          (chứa 001.jpg, 002.jpg...)
├── Vol_02/
│   └── raw/
```

### Bước 1 — Chạy thử 3 trang (3 phút đầu để khóa chất lượng)
1. Mở Photoshop → `File → Scripts → Browse...` → chọn `Photoshop_Typeset.jsx`.
2. Ở tab **`Tự động (khuyên dùng)`**:
   - Bấm **`1. Chọn thư mục truyện`** → trỏ vào thư mục ảnh gốc của tập.
   - Chọn **Engine xoá chữ**: `1107-shadow-0.5` (hoặc `Tự động`).
   - Kiểm tra **Tên bộ truyện**, **Chế độ** (`Chất lượng` hoặc preset `Cân bằng`), **Host**, **Tên model** và dán **API key** (chỉ cần dán lần đầu).
3. Dùng **`Chọn trang…`** chọn 3 trang có nhiều thoại/bóng khó nhất → bấm **`Chỉ thử tối đa 3 trang`**.
4. Mở 3 file PDF vừa xuất, kiểm tra cỡ chữ, font và văn phong dịch. Nếu ưng ý, bấm **`Dùng cả thư mục`** để bỏ giới hạn trang.

### Bước 2 — Chạy tự động cả tập không cần ngồi canh
1. **Đóng tất cả tài liệu đang mở trong Photoshop** (để Photoshop hoàn toàn rảnh trước khi vào chế độ giám sát).
2. Trên macOS, bấm **`Chạy dài tự phục hồi (macOS)`** *(trên Windows bấm **`2. Bắt đầu: thử rồi chạy`** hoặc **`Chạy cả chương ngay`**)*.
3. Bộ giám sát độc lập (`photoshop_supervisor`) sẽ tự động chạy hết cả tập:
   - Quét bóng + Baberu OCR theo lô trên `worker_daemon` nóng.
   - Dịch cuốn chiếu kèm ngữ cảnh các trang trước, tự động chờ và thử lại nếu mạng/gateway API chập chờn (`waiting_api`) hoặc tạm dừng giữ nguyên checkpoint nếu hết hạn mức API (`waiting_auth` / HTTP 402).
   - Tự động khởi động lại Photoshop giữa các lô khi RAM chạm ngưỡng để máy 16 GB RAM chạy xuyên đêm 200 trang vẫn mượt, không treo hay tràn swap.
   - Mở kiểm lại từng file xuất (`Output Integrity Gate`) để chắc chắn `100%` Type Layer còn sửa chữ được trước khi đóng dấu `verified`.

### Bước 3 — Rà soát siêu tốc sau khi hoàn tất (10–15 phút cho cả tập)
1. Xem **`BAO_CAO.html`** tự động mở cuối lượt chạy (hoặc bấm **`Nhật–Việt đã lưu`** để đọc lướt bảng đối chiếu song ngữ Nhật – Việt nháp – Việt biên tập của toàn tập ngay trên trình duyệt).
2. Mở lại script, bấm **`3. Rà soát nhanh trong Photoshop`**:
   - Công cụ lọc nhanh các trang/vùng có cảnh báo (`[CẦN CLEAN — CHỮ ẨN]`, `[CẦN DUYỆT CLEAN]` hoặc `[RÀ SOÁT CHỮ]`).
   - Với bóng muốn đổi cách ngắt dòng: chọn phương án bố cục gợi ý sẵn trong danh sách xếp hạng mà không cần gõ Enter thủ công.
3. Nếu đọc lại phát hiện muốn **đổi tên nhân vật / bỏ hậu tố `-san` / chỉnh lại cỡ chữ hoặc giãn dòng trên toàn bộ 185 file đã xuất**:
   - Vào tab **`3. Typeset & xuất`** → bấm **`Sửa PDF/PSD hàng loạt: khung / font / giãn dòng / 5 tên / dấu câu`** → công cụ tự dàn lại hàng loạt từ dữ liệu đã lưu trong vài phút, **tốn 0 đồng API và không cần quét hay clean lại**.

---

## 6. Vũ khí nâng cao cho bộ truyện dài kỳ (20–50 tập): Series Memory + Story RAG + Smart Vision

Khi dịch các bộ dài nhiều tập có hệ thống nhân vật, phe phái và thuật ngữ dày đặc, hãy mở **`Dịch AI / project… → Series Memory`** để bật bộ não liên tập:

1. **Dùng chung một kho SQLite xuyên suốt nhiều tập (`Multi-Volume Memory`, SQLite `SCHEMA_VERSION = 4`):**
   - Trong hộp thoại **`Series Memory`**, chọn **`Thư mục gốc`** (`series_root`: `.`, `..`, hoặc `../..`) và trỏ chung `database: "series-memory.sqlite3"` ở thư mục cha của bộ truyện, riêng mỗi tập một file `binding` như `vol35.binding.json`. Hộp thoại giữ nguyên `series_root` và cờ `allow_unverified_context` mỗi lần lưu. Trước khi migrate schema cũ lên v4, hệ thống tự sao lưu sang `<db>.v<N>.bak`; đường đọc (`snapshot`, `suggest_terms`) mở ở chế độ `read_only=True`.
   - Khi bấm **`Đăng ký tập/chương`** ở Tập 35, hệ thống tự động nối (`auto_link`) tên chuẩn, biệt danh, thuật ngữ và cặp xưng hô đã duyệt từ Tập 1 → Tập 34 trong cùng `series`/`edition`/`order_revision`. Bộ lọc mốc thời gian `known_from` / `valid_from` giúp chặn dữ kiện tương lai **khi thứ tự tập/chương/trang được đăng ký chính xác** (lưu ý: ảnh `vision_mode=page` có thể chứa nội dung lân cận trong cùng trang, và dữ kiện ở chế độ nháp vẫn phụ thuộc độ chính xác OCR chưa duyệt).
2. **Bật Story RAG Hybrid (`Exact` hoặc `E5 ngoại tuyến`):**
   - Kết hợp chỉ mục **SQLite FTS5 Trigram** (schema v4, bắt cụm chữ Nhật/tên riêng, giữ nguyên `user_version=3` và ghi cảnh báo nếu FTS5 lỗi để thử lại ở lần mở sau) với **Multilingual-E5** (tìm sự kiện/tóm tắt chương liên quan theo ngữ nghĩa, đã hiệu chuẩn chống nhiễu câu ngắn).
3. **Ngữ cảnh nháp (`allow_unverified_context`) và xác nhận nguồn hàng loạt (`verify_sources`):**
   - Ở bản V7, `allow_unverified_context` **mặc định bật (`True`)** cho luồng nội bộ (có thể tắt ngay bằng checkbox **`Chế độ nháp`** trong hộp thoại `Series Memory` để chuyển sang chế độ strict chỉ nhận `verified`). Khi có ngữ cảnh/vai chưa duyệt tham gia, hệ thống vẫn giữ 4 chốt an toàn: (1) `context_repair.repair()` **chỉ** tự sửa trên bóng `source_status == 'verified'`; (2) vai từ nguồn chưa duyệt gửi nhãn `draft_confirmed` thay vì `confirmed`; (3) gắn cờ `draft_unverified_context: true` vào `attempt` và `run`; (4) chặn `auto_accept` trên các dòng chịu ảnh hưởng (giữ `needs_review`).
   - Thao tác `verify_sources` (RPC `translation_verify_sources`) hỗ trợ duyệt nhanh hàng loạt nhưng **tự ghi `source_history` + `source_provenance` (`based_on: 'bulk_verify'`, `editor`)** và **tự bỏ qua** các bóng có dấu hiệu nghi ngờ OCR (`ocr_review`, `ocr_suspect`, bất đồng `visual_ocr`, `baberu_stats.max_cost ≥ 0.6` hoặc `hit_max_tokens`).
   - Nếu kho SQLite/binding gặp lỗi lúc dịch, `snapshot()` trả trạng thái `unavailable` kèm tên lỗi; `autopilot` đếm `memory_fallback_count` và ghi cảnh báo (truyền `--fail-on-memory-unavailable` để dừng nhóm thay vì fallback).
4. **Gợi ý người nói → người nghe từ hình ảnh (`Vai từ ảnh` & `Smart Vision 6.3.1`):**
   - Với các cảnh đông người khó biết ai đang nói với ai qua chữ thuần túy, mở **`Vai từ ảnh · Beta`**, gán mẫu khuôn mặt nhân vật ở vài trang đầu bằng **MAGI** (chạy offline tại máy) hoặc dùng **`Smart Vision · Bổ sung vai thiếu…`** kết hợp bộ lọc đồng thuận `6.3.1` để khoanh nhanh cặp `speaker → addressee`.
5. **Học lại từ bản sửa tay của biên tập viên:**
   - Sau khi bạn sửa câu trực tiếp trên layer chữ trong Photoshop, dùng **`Nhập sửa tay (P2)…`** để nhập ngược bản dịch đã trau chuốt vào project, sau đó vào **`Series Memory → Tóm tắt và học sửa tay…`** để rút trích cách dịch tên/xưng hô mới đưa vào kho tri thức cho các tập kế tiếp.

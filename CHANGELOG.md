# Changelog

## MMT V7 (trên `main`, gộp từ `fix/v7-audit-review`) · 2026-12-18 · Chưa gắn thẻ phát hành

- **Series Memory (SQLite `SCHEMA_VERSION = 4`) & Story RAG Hybrid:** nâng cấp chỉ mục sang SQLite FTS5 Trigram (`case_sensitive 0`) + NFKC kết hợp Multilingual-E5 đã hiệu chuẩn chống nhiễu câu ngắn; hỗ trợ `series_root` (`.`, `..`, `../..`) dùng chung kho nhiều tập (đã nối lên hộp thoại `Series Memory` kèm checkbox `Chế độ nháp` để không rơi khi lưu). Tự sao lưu `<db>.v<N>.bak` trước khi migrate schema cũ, thêm chế độ `read_only=True` cho đường đọc (`snapshot`, `suggest_terms`), không tăng `user_version=4` khi FTS5 lỗi (ghi cảnh báo để thử lại sau), và kiểm tra scope `series`/`edition`/`order_revision` + validate kiểu dict cho mọi trạng thái trong `decide_batch`.
- **Ngữ cảnh nháp (`allow_unverified_context`) & `verify_sources`:** giữ mặc định `allow_unverified_context = True` cho luồng nội bộ, nhưng khóa `context_repair.repair()` chỉ chạy trên `source_status == 'verified'`, gắn nhãn vai `draft_confirmed` cho nguồn chưa duyệt, gắn cờ `draft_unverified_context: true` vào `attempt`/`run`, chặn `auto_accept` trên các dòng chịu ảnh hưởng, và kế thừa `allow_unverified_context` từ profile đã lưu trong `memory_workbench.dispatch`. `verify_sources` ghi đầy đủ `source_history` + `source_provenance` (`based_on: 'bulk_verify'`, `editor`) và tự bỏ qua bóng có dấu hiệu nghi ngờ OCR (`ocr_review`, `ocr_suspect`, bất đồng `visual_ocr`, `baberu_stats.max_cost ≥ 0.6` hoặc `hit_max_tokens`).
- **Dịch thuật, Prompt & Autopilot:** rút gọn system prompt hệ thống (đồng thời khôi phục 5 quy tắc từng bị cắt ở `0e6630b`: Hepburn cho địa danh/chức danh/cụm cố định, người nói khác nhau có thể dùng đại từ khác nhau, không gắn `ạ` vào mọi câu lịch sự, đối chiếu ảnh với OCR & nội dung lân cận, ledger không phải bằng chứng tương lai), bổ sung quy tắc giữ danh xưng khi bỏ `-san/-sensei/-sama` trong câu `です/ます`, cảnh báo `bare_polite_vocative`, và gợi ý nhân quả `repeating_terms` cho cụm JP đã xuất hiện trước đó (`min_count=1` để bắt ngay từ lần thứ 2 trở đi, đồng thời vẫn nhận dòng gắn `ocr_suspect` nếu `visual_ocr` hợp lệ đồng thuận chính xác cụm từ đó). `autopilot` tách riêng `queue_done`/`all_completed`/`status`, CLI `translate` trả mã thoát `0` (đủ), `3` (còn dở/hủy) hoặc `4` (hết hàng đợi nhưng còn nhóm parked), `--estimate-only --preset` chạy hoàn toàn trong bộ nhớ không ghi project; `finish_reason=length` và các lỗi permanent được park ngay ở lượt đầu (`failed[].parked` đồng bộ `report['parked']`); báo rõ `series_memory` `unavailable` qua `memory_fallback_count` và thêm cờ `--fail-on-memory-unavailable`.
- **Workflow Presets & Tab `Tự động`:** nối 3 preset `fast`, `balanced` (khuyên dùng, engine `1107`, `jpn_vert`, `psm=5`) và `quality` vào CLI/RPC/UI. Tab `Tự động` trong `Photoshop_Typeset.jsx` thêm chế độ `Cân bằng` (`target_crop`, mặc định), tự nâng `detailChoice` lên `Koharu HighRes 1920` khi đã cài sẵn, ưu tiên `1107 → art_draft → baseline`, bỏ mặc định cứng `deepseek-v4.1-flash-1017`, và tùy chọn tự nối `Series Memory` đã tạo sẵn.
- **Nhận diện, OCR, Clean & Hiệu năng:** hợp nhất Koharu HighRes 1920 (giữ text mồ côi khi cắt crop OCR ở `foreign_mask(..., ocr=True)` trong khi giữ nguyên kiểm tra xung đột clean), dàn chữ tiếng Việt dáng kim cương/oval theo biên `room_shape`, cache `sha256_file`, mở quét lô trực tiếp ảnh JPEG/PNG xám (`mode='L'`; CMYK và JPEG xoay EXIF vẫn đi qua snapshot Photoshop), xả `koharu_worker` ngay sau `scan_and_ocr_batch`/`with_scan_ahead` (idle timeout 45 giây). Sửa `configure_tessdata` sang `all(...)`, thêm `animeheadsv3.onnx` vào `art_draft.required_models` + chặn `art_draft` chạy khi thiếu model mặt + sửa `flat_masks`, ghi `evidence_version`/`proof_sha256`/`proof_accel` kèm kiểm lại `protected` sau khi thay `mask = expected` ở `model_supported_text`, đồng bộ `auto_clean` của `hybrid_closed_balloon` khi `geometry_evidence ≠ 'closed_white_component'` hoặc dưới 3 ký tự CJK, và trong `chapter_export.jsxinc` giữ **hiện** layer chữ Việt (gắn nhãn `[CẦN DUYỆT CLEAN]` + ghi `export_review.clean_review`) cho các `review_ids` thực sự đã vẽ pixel (`1107` / cắt mép mờ, kèm fallback `painted_ids` khi gộp single overlay), trong khi vẫn ẩn `[CẦN CLEAN — CHỮ ẨN]` cho vùng bị guard (`1107_HIGHRES_PROTECTED`/`1107_ROLE_GUARD_*`), vùng chưa vẽ pixel và `ink_clipped_ids`.
- **Desktop export prototype (`apps/mmt-desktop` & `desktop_export.py`):** xóa trạng thái project/khóa nút xuất khi mở project B thất bại, bổ sung badge tên project và kiểm tra môi trường runtime. Sửa lỗi `start_photoshop(app)[0]` nuốt lỗi, resolve lại `pid` trước mỗi trang kèm giới hạn crash, tách `attempt_cancel` theo trang khỏi file `cancel` của người dùng để stall/timeout chỉ gắn trang `attention` thay vì hủy cả job.
- **Kiểm thử cục bộ (trên `main`):** 895/895 test Python (gồm `tests/test_desktop_export.py`, `tests/test_v7_neon_fixes.py`, `tests/test_v7_audit_review.py`), 39/39 script JS (gồm `tests/test_series_memory_ui.js`, `tests/test_desktop_project_switch.js`), `apps/mmt-desktop` (`npm run build` + `cargo test`: 3 passed, 0 failed), và `scripts/build_source_bundle.py --check` (394 tệp). Đã kiểm chứng thực tế trên bản sao tạm Vol 35 (183/183 trang đi `direct_jpeg`, quét/OCR 8 trang xám JPEG trực tiếp trong 98,21 giây, `koharu_worker` tự xả sau mỗi lô, `1107` xóa sạch 53/53 bóng không bị guard về 0 pixel mực tối trong vùng `safe`, xuất PDF+PSD qua Adobe Photoshop 2025 kiểm `type_layers`: `008.jpg` `allow_hidden_draft=false` đạt 3/3 hiện `hidden=[]`, `014.jpg` 11/12 bóng đã vẽ hiện và chỉ ẩn duy nhất `B009` rỗng pixel). Chưa có benchmark trọn gói toàn tập từ ảnh gốc tới bản biên tập cuối trong repo; các hạng mục để mở gồm Desktop P2 (`#7–#15`), `#22` (`--max-cost`), `#24`, `#27–#29`, giấy phép `balloon.onnx` / Tauri ACL / Windows (cần đóng trước khi phân phối ra bên ngoài), 21 mục P3 nhỏ, và `U5` (`MMT_APP_DATA_DIR` / xuất bản phẳng gọn).

## Trên main · 2026-12-13 · Chưa gắn thẻ phát hành

- Nối Series Memory qua các tập cùng bộ, gắn dữ kiện có nguồn theo bóng, xem ngữ cảnh đã gửi trong Draft và Review, kiểm tra ID phản hồi và tách dữ kiện chờ duyệt.
- Thêm bộ lọc cảnh, MAGI gợi ý vai theo yêu cầu, tóm tắt chương và đề xuất tên, xưng hô từ sửa nghĩa. Story RAG Exact/E5 và QA nâng cao vẫn là tùy chọn.
- QA v7.4 thêm mốc chuyển người nghe trong cùng một ID, kiểm cách đọc tên công ty và tiếng lóng. Thêm kiểm phiếu chấm mù đảo nhãn. Lượt dịch đang chạy giữ cấu hình cũ.
- Cập nhật kiểm tra đầu ra, biên nhận và quy trình chạy tiếp. Bổ sung tài liệu kiểm thử, nghiên cứu, kế hoạch desktop và danh sách tệp đóng gói.
- Kiểm tra cục bộ qua 808 test Python và 37 script JS. Vol 29 có 4 → 4 và 2 → 2 bóng bị gắn lỗi, chưa đạt ngưỡng giảm 20%. Ưu tiên cải thiện người nghe ngoài khung, sai nghĩa chung và thiếu dữ kiện.

[Hướng dẫn](docs/runtime/upgrade-status.md) · [Kết quả, giới hạn và việc còn mở](docs/research/README.md)

## MMT V6.0.0 · 2026-12-11

### Có trong bản phát hành

- OCR tiếng Nhật có thêm bước kiểm những ký tự dễ nhầm như `口` và `ロ`, hỗ trợ nhận diện chữ in ngoài bóng. Vùng mới cần được duyệt trước khi làm căn cứ cho clean.
- Clean dùng bằng chứng nhận diện chữ để xử lý nét mực còn sót gần viền. Các vùng thiếu bằng chứng phân biệt chữ và nét tranh tiếp tục được đánh dấu để xử lý tay.
- Khi việc lưu bị gián đoạn, bộ giám sát kiểm tra PDF, sidecar và checkpoint trước khi tiếp tục. macOS có thêm tín hiệu swap để thu nhỏ lô ở checkpoint. Bước đối chiếu ảnh nguồn và một số phép đo trong dàn chữ dùng ít bộ đệm hơn.
- Translation V4 cập nhật prompt hội thoại và QA hậu tố tên. Series Memory lưu dữ kiện cùng bằng chứng và mốc xuất hiện. Story RAG và pre-scan dùng theo lựa chọn. Local/Hybrid yêu cầu endpoint và model hợp lệ. Đối chiếu bản tham chiếu vẫn là tính năng beta.
- Dàn theo thùy xếp dọc là tùy chọn thử nghiệm, mặc định tắt. Hai hoặc ba đoạn đã xuống dòng có thể được dàn trong một layer chữ chỉnh sửa được khi hình học và biên chữ đạt kiểm tra.

### Kết quả kiểm chứng

| Đối chứng | Kết quả |
| --- | --- |
| Clean Vol 27 | Số trang cần xử lý giảm từ 64 xuống 36 trên 187 trang. Tập số liệu gồm các trang chạy lại và kết quả đã lưu cho phần còn lại. |
| OCR Vol 35 | Giảm từ 24 xuống 22 lỗi trên 1.518 ký tự thuộc 13 trang kiểm chứng. Tìm lại nội dung chính ở 7/14 trang trước đó chưa có vùng OCR. |
| Khôi phục Vol 27 | Thử ngắt Photoshop lúc lưu, mất worker và hết dung lượng. Phép kiểm riêng ở bước công bố đầu ra dùng PDF đã lưu, tiếp tục đến 187/187 và giữ nguyên hash cùng ba sửa chữ đã duyệt. |
| Vol 27 dưới tải RAM 3,5 GiB | Xuất 12 PDF trong 327,7 giây so với 332,9 giây và ghi ít hơn 223 MiB swap. Photoshop mở lại đủ 66 layer chữ. Đỉnh RAM gộp tăng từ 3.084 lên 3.400 MiB ở bước clean trang 042. Hai lượt có mức swap đầu khác nhau. |
| Bật/tắt nhiều thùy trên Vol 22 | Đủ 199 PDF và 1.177 layer chữ. Cả hai cấu hình còn 53 trang cần xử lý, gồm 31 trang có bóng không vừa và 25 trang có câu chưa ghép. Mapping lưu sẵn có 0 vùng đủ điều kiện kích hoạt, nên hai bộ PDF trùng mã SHA-256. |

### Lỗi còn lại và việc sẽ cải thiện

- **OCR và clean.** Tiếp tục kiểm chữ Nhật mờ, nhỏ, nghiêng, dấu câu, số trong tiêu đề và chữ ngoài bóng. Giảm số ca clean tay khi chữ chạm viền, đè nét tranh hoặc nằm trên screentone.
- **Tốc độ, RAM và recovery.** Giảm đỉnh bộ nhớ ở worker clean, đo lặp thời gian và swap khi chạy cả tập. Tiếp tục kiểm phục hồi, scratch disk và xuất Photoshop native trên Windows.
- **Chất lượng dịch.** Đo lại đúng nghĩa, tên và xưng hô với OCR và model cố định. Cải thiện nhận diện người nói và người nghe có editor xác nhận. So Story RAG exact với lượt tắt trước khi đo lợi ích thêm của E5 trên mẫu mới. Chất lượng model dịch local vẫn cần nghiệm thu.
- **Dàn chữ và ghép vùng.** Đo trên tập có đoạn đã gán đúng thùy. Cải thiện bóng lệch trục, câu không vừa cỡ tối thiểu và câu chưa ghép vùng.
- **Cài đặt.** Kiểm lại bộ cài và tải model trên máy mới. Quyền phân phối lại và quyền thương mại của một số model cần được xác minh riêng.

[Hướng dẫn nâng cấp và thiết lập mặc định](docs/runtime/upgrade-status.md)

## 1107-ui.6 — 2026-11-14

- Thêm style theo bộ truyện, nhập JSON TypeR và lựa chọn xuống dòng trong Rà soát nhanh; tự xếp hạng phương án khi typeset.
- Lưu văn phong/quy tắc xưng hô theo bộ truyện, bộ nhớ thoại trước có giới hạn và lượt kiểm tra ngữ cảnh tùy chọn sau mỗi nhóm (thêm lượt API). Giữ cấu hình lượt cũ khi tiếp tục.
- Auto leading đo chiều cao chữ trong câu thực tế. Chế độ Đồng đều được thu nhỏ có kiểm soát đến 65% cỡ chuẩn cho bóng hẹp; Cố định tuyệt đối vẫn từ chối câu không vừa.
- Chữ vẫn không vừa được giữ ẩn thay vì kéo rộng đè tranh. Sửa hàng loạt dùng cùng bộ dàn chữ, giữ trạng thái ẩn của vùng chưa clean và cập nhật metadata bên cạnh PDF/PSD.
- Báo cáo ghi nhận các vùng phải dùng cỡ nhỏ. Đã kiểm tra dàn lại 12 vùng của ba trang thử bằng Photoshop 2025 trên macOS, xuất lại PDF giữ layer và kiểm tra hình render. Chưa xác thực native Windows hoặc toàn bộ font.

## 1107-ui.5 — 2026-11-14

- Chạy dài tiếp tục đúng checkpoint, thử kết nối lại Photoshop an toàn, chờ cập nhật API key hoặc phục hồi upstream thay vì bỏ nhóm dịch.
- Thoại mặc định là Horizontal Paragraph Text, giãn dòng theo dấu tiếng Việt; cache số đo font và giảm thao tác lặp khi ước lượng cỡ chữ.
- Thêm sửa hàng loạt PDF/PSD cũ, đổi tối đa ba tên, rút phần tên và bỏ kính ngữ cho mọi tên. Giữ layer và checkpoint theo thiết lập; lỗi lưu không âm thầm flatten PDF giữ layer.
- Lượt dịch mới nhận ngữ cảnh Nhật–Việt trước đó, mặc định sáu câu; bổ sung quy tắc giữ xưng hô và hậu xử lý kính ngữ có gạch nối.
- Snapshot PNG nén lossless; xóa snapshot kiểm tra sau khi đối chiếu thành công. Thêm công cụ nén cache PNG cũ, kiểm tra nguyên vẹn dữ liệu ảnh và metadata trước khi thay file.
- Kiểm thử native trên Photoshop 26.11.7/macOS; chất lượng dịch toàn volume mới và vận hành native Windows vẫn cần đối chiếu thực tế.

- Đưa Magi vào profile `1107` (manifest có pin SHA-256) và dependency PyTorch/transformers vào `requirements-ai.txt`, để checkbox Magi sẵn sàng sau cài đặt chuẩn. Tải thêm khoảng 2 GB.
- Sửa PDF xuất từ script quá nặng: nén JPEG, không thumbnail; PDF mặc định flatten, PDF giữ layer (nhúng cả PSD) thành tùy chọn riêng.
- Chế độ `coreml` chỉ áp dụng cho model đã kiểm chứng; trước đó ép mọi model qua CoreML làm batch chậm.
- Cache model Comic Text Mask và chuyển AOT sang device một lần để giảm lag preview.
- Tách bong bóng nối nhiều phần (từ 3 phần) bằng cắt lồng nhau; chạy cả khi OCR tin cậy cao nhưng bubble chứa nhiều nhóm chữ. Chưa kiểm chứng trên mẫu thật.
- README viết lại: hướng dẫn cài lần đầu cho Apple Silicon và NVIDIA CUDA, luồng sử dụng, xử lý sự cố.
- **1107-shadow-0.5**: thêm `engines/role_guard.py` — rào sau clean, giữ nguyên ảnh gốc cho vùng không phải thoại bubble. Chữ tự do (`comic_text_ai` không nằm trong bubble) không được xử lý; ô chữ nhật hoàn hảo mang chữ display dày (banner/logo kiểu "新連載") được hoàn nguyên. Bóng thoại thường và bóng vẽ tay không bị ảnh hưởng. Ngưỡng hiệu chỉnh trên 1 mẫu dương tính duy nhất: cần thêm dữ liệu gán nhãn.
- Kích hoạt tăng tốc phần cứng NVIDIA CUDA (`CUDAExecutionProvider`, PyTorch CUDA) với fallback CPU; thêm `--accel`/`MANGA_ACCEL=cuda`.
- `doctor` nhận `models/tessdata` cục bộ và yêu cầu thêm ngôn ngữ `vie`.

## 1107-ui.4 / 1107-shadow-0.4 — 2026-11-07

- Đưa engine 1107 vào registry có version; preview và clean từ Photoshop dùng cùng handler. Baseline giữ mặc định.
- Giữ checkbox clean theo lựa chọn người dùng, xử lý opt-out và loại cờ force Baseline khi chuyển engine; không dùng flag scan cũ để âm thầm bỏ chọn region.
- Giao diện bốn tab, khóa input không tương thích với engine, kiểm tra readiness model/dependency và giữ engine khi tiếp tục hàng chờ.
- Tích hợp general/border/ownership recovery và flat-paper background field. Sửa hình chữ mờ do fill stencil và polygon thiếu phủ vùng đã clean.
- Trace theo region lưu mask, reason, crop transform, config và bằng chứng phục vụ so sánh/rollback. Output 1107 cần duyệt.
- Xuất PSD/PDF/JPEG CMYK theo Color Settings của Photoshop, giữ layer; PNG preview RGB.
- Detect macOS ARM/CoreML, CUDA và CPU fallback; cache/hashing tài nguyên. Đã thử native Apple M4; Windows/NVIDIA chưa được xác thực native.
- Đóng gói source không weights/dữ liệu truyện, downloader pin revision/checksum, CI và smoke test cấu hình local. Loại runner benchmark lịch sử khỏi bản phát hành.

Bản 0.4 được người dùng duyệt trên mẫu Chef047 sau kiểm chứng composite CMYK. Điều này không chứng minh toàn volume hoặc mọi artwork khó đã clean an toàn. Chi tiết: [báo cáo kiểm chứng](docs/validation/1107_flat_field.md).

## Cài đặt đa nền tảng và model auto

- Bộ cài chung Python 3.12, wrapper Windows/macOS/Linux, profile auto đủ Baberu, CTD/LaMa, head và Tesseract languages (~653 MB).
- Manifest dùng chung cho downloader/preflight; tải có retry, kiểm tra size/SHA-256, không ghi đè file bằng download lỗi.
- Doctor theo profile kiểm tra import thư viện thực tế và model; phát hiện Tesseract trên Windows, hỗ trợ đường dẫn Unicode.
- Thêm CI kiểm tra bộ cài trên ba OS; bổ sung hướng dẫn cài từ GitHub và phân biệt model tùy chọn/Magi.

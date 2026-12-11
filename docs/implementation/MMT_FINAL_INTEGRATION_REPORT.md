# MMT · Final Integration Report · 11/12/2026

Ứng viên tích hợp local `codex/mmt-final-integration` ở trạng thái **PASS_WITH_CONDITIONS**. Main `08ce32f14f6e1ef1dc8c68fc208272555f070222` và nhánh audit `2e47281e68f6765dc50678bd0db2379eed9316f3` giữ nguyên. Ứng viên có 14 commit đã chọn, một commit công cụ editor và commit tài liệu. [Manifest SHA và rollback](MMT_RELEASE_CANDIDATE_MANIFEST.md)

## Xác minh phạm vi

- Áp lần lượt đúng 14 commit được chỉ định trong RC audit. Không mang theo `6d71c33` (harness P9), `c87697d` (bộ tài liệu overnight) hay `2e47281` (commit báo cáo audit). Phần hướng dẫn runtime và các tài liệu đang dùng có phiên bản ở nhánh tích hợp.
- Không thêm dependency mới. P6 dùng SQLite của Python. P8 dùng NumPy/SciPy hiện có trong nhóm AI. Trình tạo ảnh minh họa dùng Pillow hiện có. Source ZIP giữ `models/NOTICE.md`, các file yêu cầu dependency và kiểm held-out. Không đóng wheel, weights, ảnh truyện, dữ liệu development, khóa hoặc báo cáo nội bộ. Quyền phân phối/thương mại balloon model tiếp tục **UNRESOLVED**.
- P4-A giữ freeze. P5 và P7 mặc định tắt. P6 mặc định tắt. Diff không thay `prompts.py`, `qa.py`, các model/license notice, held-out manifest hoặc mã Output Integrity Gate.
- Diễn tập `git revert --no-commit` theo thứ tự ngược trên clone tạm với đủ 14 commit và công cụ editor. Cây Git dưới index trở lại đúng baseline, không đổi main. Rollback code không khôi phục tự động SQLite hoặc kết quả editor.

## Kết quả test và chênh lệch bộ cũ

| Mốc | Python | JS | Phạm vi |
|---|---:|---:|---|
| Audit branch `2e47281` | 660 | 37 | Chạy lại Python và lập inventory test ID |
| Source ZIP audit giải nén | 653 | 37 | Hai bộ benchmark lịch sử nằm ngoài source allowlist |
| Đúng 14 commit trên baseline | 659 | 37 | Harness P9 nằm ngoài stack |
| Nhánh tích hợp cuối | **662** | **37** | Thêm ba regression cho công cụ editor |
| Source ZIP cuối giải nén | **655** | **37** | Bao gồm công cụ editor và regression |

Mọi lần discovery mới có **0 skip, 0 expected failure, 0 lỗi import/discovery**. Hai test sampler Phase 1B chạy riêng từ checkout Git và pass. Sampler nằm ngoài default discovery và source ZIP nên không tính vào chênh lệch trên. Bundle dùng dependency đã có trên máy kiểm thử. Đợt này chưa làm fresh installation hoặc Windows native.

**Bảy test dev-only vắng trong ZIP cũ và ZIP cuối.** Các runner `tools/eval_gold.py` và `tools/build_style_bank.py` không thuộc allowlist phát hành. Cả bảy đã chạy trong worktree.

- `test_translation_eval_gold.GoldBenchmarkTest.test_fixed_sample_has_15_distinct_pages_across_all_six_scenes`
- `test_translation_eval_gold.GoldBenchmarkTest.test_live_uses_saved_images_and_profile_on_a_copy_and_archived_uses_no_api`
- `test_translation_eval_gold.GoldBenchmarkTest.test_markdown_distinguishes_blank_from_missing_output`
- `test_translation_eval_gold.GoldBenchmarkTest.test_scores_improvements_regressions_and_empty_outputs_separately`
- `test_translation_style_bank.TranslationStyleBankTests.test_four_jobs_rank_shorter_corrections_and_skip_benchmark_pages`
- `test_translation_style_bank.TranslationStyleBankTests.test_frozen_pages_never_enter_style_examples_or_name_catalog`
- `test_translation_style_bank.TranslationStyleBankTests.test_names_append_only_to_the_selected_profile_and_are_idempotent`

**Một test P9 vắng trong stack 14 commit và nhánh tích hợp.** ID `test_inpaint_block_diagnostic.InpaintBlockDiagnosticTest.test_candidate_copies_only_inside_identical_mask_and_skips_far_blocks`. Có trong audit và ZIP của audit, vì hai môi trường này có harness P9. Không có test ID mới trong hai phép so sánh lịch sử. Canvas P9 giữ kết quả cũ và không được promote.

## P6, benchmark và P8

- Bộ development «The Tide Lantern» gồm 12 trang nguyên bản dạng minh họa, 11 ca context và **8 đề xuất, 0 fact được duyệt**. Công cụ hiển thị ảnh, câu nguồn, OCR revision, source reference, thời điểm biết và khoảng hiệu lực. Lệnh chọn rõ actor và revision cho accept, edit, reject, revoke. Edit chỉ sửa fact đang proposed và không đổi approval. Dùng store hiện hữu và audit log, không tự suy quyết định từ output P2.
- Chuẩn bị A (V4), B (exact lexical SQL với rào causal và scope giữ nguyên), C (thêm role/xưng hô có hướng và cách dùng context P6), D (local model). Gói chứa JSON snapshot và CSV trống có các chỉ số lỗi/effort. Chưa có response thật, token usage hay phiếu editor. B/C của pack sạch chưa có fact đã duyệt. Không chạy benchmark chất lượng hoặc tự tạo số.
- P8 dùng matcher đã tích hợp và xuất hàng chờ HTML/JSON offline. Fixture nguyên bản có 2 cặp candidate, 2 vùng reference unmatched và 1 cặp cần đối soát. Mục chuẩn tổng hợp do tác giả khai báo nằm riêng khỏi tệp nhãn editor. Dữ liệu reference thật cần đúng quyền, series/edition, cặp trang cha, ảnh/crop, OCR, region ID và source revision. Công cụ không ghi đè bản dịch hoặc tự cấp approval.
- Bộ prober nguyên bản là bước chuẩn bị development. Nghiệm thu real-world còn cần corpus thật đã xác nhận quyền sử dụng, tách khỏi P2, Phase 1B và held-out. [Hướng dẫn thao tác cụ thể](MMT_EDITOR_EVALUATION_WORKFLOW.md)

## Native smoke · một trang tổng hợp

Kiểm trước Photoshop 2025 có 0 tài liệu, kiểm lại khi gọi script và chỉ thao tác trang do harness tạo. Native snapshot thành công. OpenCV scan chạy và trả **0 vùng tự động** trên fixture này. Dùng một vùng chỉ định và mask chỉ chứa chữ trong mẫu tự dựng để thử đường clean hiện hữu. Clean áp dụng B001, không giảm guard. CLI nhận Draft và Integrated Review qua fixture synthetic, P6 tắt và resume không gọi lại request. Giai đoạn typesetting/export gặp **AppleEvent timeout −1712**. Không có PDF, receipt hay checkpoint xuất mới. Kiểm UI thấy hộp thoại Manga Typesetter đang mở; giữ nguyên hộp thoại và dừng native smoke. Chưa xác minh được mở lại PDF, receipt, resume xuất và bảo toàn sửa tay native ở phiên này. Các regression Python/JS tương ứng đạt; chúng không thay thế native evidence.

## Phạm vi nghiệm thu

Chưa push, merge main, gọi API trả phí, tải model lớn, mở khóa chấm mù hoặc sửa production data. Giữ nguyên P2 25 ứng viên, Phase 1B 120 development, 116 held-out và local changes của chủ dự án. [Checklist nghiệm thu](MMT_PRODUCTION_ACCEPTANCE_CHECKLIST.md)

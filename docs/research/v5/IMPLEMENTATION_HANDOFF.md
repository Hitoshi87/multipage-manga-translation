# MMT V5 — Bàn giao triển khai sau phê duyệt

Mốc làm việc là `main@3ea1760ee7339a673c7a0187ff28e2e116e5187e`. Chọn đúng mã gói được duyệt. H0 là hotfix độc lập. P1–P9 có thể giao riêng theo bảng dependency trong [roadmap](R05_FINAL_ROADMAP.md#gói-công-việc-theo-thứ-tự-phụ-thuộc). Mọi mục dưới đây là công việc tương lai. Giữ riêng hai sửa local ở `translation/prompts.py`, `translation/qa.py` và công việc trong `docs/plans/`.

## Đầu vào và quyền sở hữu

| Dữ liệu | Cách dùng |
|---|---|
| Project Vol 35 (cục bộ) và checkpoint cùng lượt (cục bộ) | Đọc gốc, thử trong thư mục riêng. SHA-256 project lúc R05 là `61215f69c767626f2934e375d3dec252e6677f7937498a83a2640b4c473908b2`. Nếu đã đổi, ghi lại phiên bản và so lại các fixture liên quan. Rà cả đường dẫn tuyệt đối trong JSON, mapping, manifest và sidecar trước replay để mọi đích ghi trỏ vào bản sao. |
| [Bốn job sửa tay và quy tắc ghép](R04_PRODUCTION_QUALITY.md), [danh sách trang held-out](../../../tools/eval_pages.json), [style bank](../../../tools/build_style_bank.py#L34) | Job Vol 31–33 là đầu vào ứng viên. Giữ bản đọc riêng cho gold và hash loại khỏi training/retrieval. Không nhập job vào project thực để tạo fixture. |
| Crop và tọa độ (`work/r03-terra/regions.json`), result của clean replay (`work/vol35-clean-coverage/final/results.json`), PDF trước/sau (`work/vol35-clean-coverage/pdf-before-after.png`) | Ảnh native cho Terra và mask/overlay cho đối chiếu tự động. PDF replay chỉ typeset một số vùng. Đối chứng cả trang cần dựng lại cùng mapping. |
| Clone local đã ghim (cục bộ) | `lilybeta@3f75b9b`, `MangaT@918c65f`, `manga-translator-ui@aded1be`. File, hàm, license và cách kế thừa đã chốt trong [ma trận](R05_FINAL_ROADMAP.md#ma-trận-kế-thừa-công-nghệ). Chỉ đọc lại file liên quan nếu gói cần port một phần cụ thể. |

Giao tiếp qua bridge giữ lock của `cli.py:49 dispatch` và `:63 _dispatch_with_project_lock`. Dùng `service.same_source:72` và guard source/context/profile của API duyệt. Một trường hợp lệ có thể dùng cách tính digest cũ nếu project thỏa điều kiện tương thích. Không dùng so sánh chuỗi hash tự viết thay cho contract hiện tại. Lệnh mới ghi project phải đi qua dispatch có khóa. Tránh lấy lại cùng khóa bên trong handler. Photoshop là chủ duy nhất của thao tác sửa/lưu tài liệu.

## Trình tự giao việc

H0 và P1 độc lập. Sau P1 có thể mở P3, P5 và P7. P2 và P4 còn cần H0. Sau P2, mở P6 khi có bằng chứng do người duyệt và mở P8 khi có edition đã ghép chuẩn. Sau P5, chỉ mở P9 nếu trace giải thích được chi phí hoặc tái lập lỗi ở crop. Các nhánh dùng chung JSX hoặc ảnh chuẩn nên đo trên bản sao riêng rồi mới thử kết hợp.

### H0 · Sửa layer và duyệt nghĩa *(Trạng thái: ĐÃ COMMIT LOCAL `a018489` — PASS WITH CONDITIONS)*

1. Đã commit local độc lập chỉ 3 file H0 (`Photoshop_Typeset.jsx`, `tests/test_h0_review_intent.js`, `tests/test_h0_approval_contract.py`) tại SHA `a018489b184f3958621ac0a3e54fde8297cb715f`; giữ nguyên `prompts.py`/`qa.py`, chưa push remote.
2. Đã gỡ lệnh gọi `translation_accept` trong `reviewRelayout`, tách `openTranslationReview` dùng chung, giữ riêng 3 ý định và thông báo lỗi thật ở từng điểm lưu/RPC.
3. Bằng chứng: 9 bộ JS test, 27 test Python và 9/9 kịch bản native Adobe Photoshop 26.11.7 trên bản sao cô lập Vol 35 trang 005. Diff tách riêng: `docs/implementation/H0_Photoshop_Typeset.patch`. Rollback độc lập: `git revert a018489b184f3958621ac0a3e54fde8297cb715f`. Điều kiện xác nhận mắt người bố cục ScriptUI thực hiện trước merge chính thức.

### P1 · Bộ đo trên bản sao *(Trạng thái: ĐÃ COMMIT LOCAL `050c685` — PASS)*

Đã commit local độc lập chỉ 8 file P1 tại SHA `050c685ab8a86f3c3b651f2fe9c33590ae19936e` (chưa push remote). Bộ đo opt-in (mặc định OFF) qua `manga_ai/perf_trace.py`, `magi_layout.py`, `cli.py`, `worker_daemon.py`, `scripts/core.jsxinc` (`MTA.perf`) và `Photoshop_Typeset.jsx`. Đã qua 32/32 JS + 564/564 Python, pixel composite OFF/ON `max_abs_diff = 0`, overhead Photoshop **−0,70%** *(trong dao động benchmark, không coi là tăng tốc)* và MAGI warm **+0,68%**. Phát hiện chính: `text_layer_creation` p50 `8,9258 s` cao gấp ~8,3× `pdf_save_first` (`1,0713 s`, mở thêm nhánh benchmark `P4-B`), MAGI reload sau eviction chỉ `0,63–0,67 s`, lỗi đĩa trang `014.jpg` chưa tái hiện được. Báo cáo đầy đủ tại [P1_PERFORMANCE_REPORT.md](../../implementation/P1_PERFORMANCE_REPORT.md). Rollback độc lập: `git revert 050c685ab8a86f3c3b651f2fe9c33590ae19936e`.

### P2-A · Feedback Importer Backend *(Trạng thái: ĐÃ COMMIT LOCAL `c565336` — PASS)*

Đã commit local 3 file (`manga_ai/feedback_importer.py`, `manga_ai/cli.py`, `tests/test_p2_feedback_importer.py`) tại SHA `c565336fbb067bfcbf2c9555432d4031130a4124`. Read-only discovery cho job + sidecar, `make_decision_id()` xác định, ép held-out phía server (`tools/eval_pages.json`), chặn legacy thiếu `source_revision`/`manifest`, 3 ý định tường minh dưới `project_lock`, biên nhận pending + `reconcile_receipts`. Dry-run Vol 31–33 tái hiện chính xác `1.051 / 1.032 / 972 / 861 / 2 / 169` + `19` thiếu log + `19` xóa + `60` bóng trùng job + `48` held-out. Rollback độc lập: `git revert c565336fbb067bfcbf2c9555432d4031130a4124`.

### P2-B · Editor Integration trong Photoshop *(Trạng thái: ĐÃ COMMIT LOCAL `4f462b4` — PASS, UI `1107-ui.7`)*

Đã commit local 3 file (`Photoshop_Typeset.jsx`, `scripts/core.jsxinc`, `tests/test_p2b_feedback_ui.js`) tại SHA `4f462b40e8accdfef2961900fa54678fed7cd47e`. Đạt 33/33 JS + 573/573 Python, 7/7 bước smoke native Adobe Photoshop 26.11.7 trên `1107-ui.7` và được editor chấp thuận trực quan. Rollback độc lập: `git revert 4f462b40e8accdfef2961900fa54678fed7cd47e`.

### P2 Pilot · Human Acceptance *(Sẵn sàng cho editor thật)*

Gói cô lập sạch 25 ứng viên ngoài held-out (20 candidate + 5 conflict) tại `work/p2_pilot_25_sandbox/pilot_batch_25.json` trỏ hoàn toàn tới bản sao dự án/PDF riêng. Không giả lập quyết định hay thời gian editor. Xem chi tiết tại [P2_IMPLEMENTATION_REPORT.md](../../implementation/P2_IMPLEMENTATION_REPORT.md).

### P3 · Kiểm tra OCR tại nguồn thực sự dùng để dịch *(Trạng thái: ĐÃ COMMIT LOCAL `ef5e963` — PASS WITH CONDITIONS)*

Đã commit local độc lập chỉ 5 file P3 (`evidence.py`, `grouping.py`, `service.py`, `cli.py`, `tests/test_p3_ocr_audit.py`) tại SHA `ef5e963a7b278b44a138c4b301e8539db39325b3` (chưa push remote). Kiểm tra `source_revision`, `image_digest`, crop `box`, `origin`, `status == 'proposed'`; chặn sentinel & `raw_ocr` cũ của nguồn sửa tay khỏi prompt; sửa lỗi nổ 100% Vision sau SP1 và tách 3 chỉ số đo trong `audit_ocr_sources()`. Kết quả: **589/589 Python + 34/34 JS PASS**; audit 145 segment Vol 35 sau SP1: Vision eligible **97,93% → 21,38%** (`142 → 31`), request ước tính **21 → 7** *(không diễn giải thành chi phí API thực tế)*, sentinel prompt **142 → 0**, bảo toàn **6/6 lỗi đã biết** *(không diễn giải thành recall tổng thể 100%)*, báo cáo rõ 3 FN & 11 FP, không mặc định `punctuation_only` vô hại về nghĩa. Rollback độc lập: `git revert ef5e963a7b278b44a138c4b301e8539db39325b3`. Xem chi tiết tại [P3_IMPLEMENTATION_REPORT.md](../../implementation/P3_IMPLEMENTATION_REPORT.md).

### P4-A · Typesetting Quality (ngắt cụm tiếng Việt 3 tầng trong hai planner) *(Trạng thái: PASS WITH CONDITIONS — commit local `52ff22c`, chưa push)*

Đã commit local độc lập `52ff22c1f33791698fe1bda208de8c99b07209ff` (chỉ 3 file: `manga_ai/layout_plan.py`, `scripts/core.jsxinc`, `tests/test_p4a_vi_typesetting.py`; rollback `git revert 52ff22c1f33791698fe1bda208de8c99b07209ff`). Triển khai 3 tầng (Hard / Semantic / Visual) song song Python ↔ ExtendScript ES3 với `W2b_s0.80` (`qualityScale = 0,80`), MIT attribution Lilybeta `vi_words.py`, nhận diện tên riêng trước uppercase, tách trùng `FINAL_PARTICLES`, bảo vệ cỡ chữ mềm lồi `1.2*drop + 6*drop^2`, tiền tính toán `prepareWrapContext()` ES3 và dung sai float `> 1.01` trong `paragraphText()`. Kết quả: **598/598 Python + 34/34 JS PASS**, parity **118/118 (100%)**; tổng native placement trên Adobe Photoshop 26.11.7 thật **229/230** (`118/118` dev + `111/112` held-out; 1 ca chung min-size `v31_052 B006`), **0 regression mới**, **0 lỗi `paragraphText`**, 7/7 PDF mở lại 100% `LayerKind.TEXT`. Dev: cờ lõi **−52,08%** (`48 → 23`), `size p50` **0,00%**, `width CV p50` **+10,62%** (~`+10,8%`), 7 bóng giảm >5%, typeset **−1,06%**. Held-out (đánh giá 1 lần sau chốt, không tinh chỉnh lại): cờ lõi **−45,61%** (`57 → 31`, không tuyên bố đạt ngưỡng 50%), `size p50/p10` **0,00%**, `width CV p50` **+16,91%** (~`+16,7%`), 0 bóng giảm >5%, typeset **+2,45%**. Chưa tuyên bố giảm thời gian sửa tay hay tăng tốc đáng kể; đánh đổi `width CV` chờ editor đánh giá. Xem chi tiết, hướng dẫn tái lập và ảnh A/B sạch tại [P4A_IMPLEMENTATION_REPORT.md](../../implementation/P4A_IMPLEMENTATION_REPORT.md).

### P4-B · Typesetting Performance *(Benchmark — mở mới từ bằng chứng P1, chưa triển khai)*

P1 đo `text_layer_creation` p50 `8,9258 s/trang` (cao gấp ~8,3× `pdf_save_first`). Trước khi sửa bất kỳ tối ưu nào, dùng `MTA.perf` để profile chi tiết bên trong `MTA.addBubbleText`: đo font & tỷ lệ hit/miss của font metrics cache, chi phí Photoshop DOM vs Action Manager, đếm số lần layout probe/resize/effect/cập nhật layer trên mỗi bóng và phát hiện thao tác lặp thừa. Không giả định nguyên nhân trước khi có số đo. Mục tiêu thử nghiệm: giảm ≥20% `text_layer_creation` trên bản sao Vol 35 mà không đổi chất lượng dàn chữ, font, glyph bounds, visibility và native editability.

### P5 · Chẩn đoán route và quầng clean

Join `mapping.id`, manifest, `region_results`, `art_inpaint_ids`, `tone_restore_ids` và overlay của **cùng replay**. `engine_art_draft.py:122–130` dùng chung danh sách ID cho gradient/tone, còn flat fill được gộp vào `applied`. Khi metadata chưa tách được nhánh, bổ sung trace opt-in ngay tại quyết định trên bản sao. Không suy route từ màu quầng. Xuất cho Terra raw, alpha, composite cùng tọa độ và digest. Ghi riêng quan sát, route đã xác minh và nguyên nhân giả định. 008 B001, 021 B006, 026 B001 là đối chứng giữ để sửa tay. Đòi bằng chứng native rằng layer Việt ở trạng thái ẩn sau lưu đối với vùng bị chặn. P5 kết thúc được bằng kết luận chưa đủ căn cứ đổi thuật toán.

### P6-A · Memory Foundation (SQLite schema, provenance & invalidation)

Đặt module SQLite phụ trợ riêng tại `manga_ai/translation/series_memory.py`, mở tùy chọn khi đã có bằng chứng xác nhận từ P2. Dùng schema tối thiểu trong [R02](R02_CONTEXT_MEMORY_RAG.md#schema-và-vòng-đời-đề-xuất) gồm `source_revision`, `evidence`, `entity`, `claim`, `claim_evidence`, `attribution`, `review_event`, `dependency`, `context_snapshot` (mở sẵn chỗ cho `fact`/`summary_member` ở V5.1+). Evidence giữ ID nguồn, quote, artifact/revision, quyền dùng và quyết định. Thu hồi quyết định hoặc đổi nguồn phải đưa dẫn xuất ra khỏi truy vấn hiện tại mà vẫn giữ lịch sử append-only. Ghi thay đổi và tăng memory revision trong cùng transaction SQLite; thiếu/hỏng DB phải fallback sạch về V4.

### P6-B · Character & Terminology Memory (tên, thuật ngữ, xưng hô có hướng & gán vai)

Xây trên P6-A và nối `cast.py:111 render_prompt`. Quản lý entity, alias, thuật ngữ và luật xưng hô có hướng `A→B` (tách rõ tự xưng và gọi đối phương) theo `known_at` và khoảng hiệu lực `[valid_from, valid_to)`. Bổ sung luồng **gán speaker/addressee thủ công hoặc bán tự động** (chọn từ Cast Registry hoặc xác nhận gợi ý cục bộ theo trang, giữ mặc định `unknown` khi thiếu bằng chứng) để V5 sử dụng được luật cặp ngay mà không phụ thuộc vòng vào Speaker Attribution tự động ở V5.1+. Câu được duyệt nghĩa chỉ là nguồn để editor xét một claim; hai luật xung đột cùng phạm vi chuyển hàng đợi xử lý.

### P6-C · Translation Integration (truy xuất SQL vào payload & cache)

Xây trên P6-B. Tra SQL trước khi dựng payload nhóm tại `continuity.py:26,65` và `service.py:776 run_group`. Lọc đúng series/edition và mốc của **target sớm nhất**. Tri thức lấy từ bản dịch chỉ được dùng từ nhóm trước đã chốt. Thiếu mốc lộ hoặc chất lượng bằng chứng thì bỏ qua. Khi speaker hoặc addressee `unknown`, không áp luật cặp. Hash context snapshot vào cache draft (`service.py:882`). Draft và Integrated Review dùng cùng snapshot. Nếu dữ liệu đổi giữa lúc chờ, kiểm lại trước publish và loại kết quả stale. Thử restore backup, project cũ không có DB, hai editor đồng thời, đảo A→B, spoiler cùng chương, đổi ordinal và thu hồi evidence. Đo riêng B = SQL so với A = V4 cùng profile đã loại rò rỉ. Chưa cho E5 hoặc Qdrant vào prompt.

### P7 · Scan-ahead từ snapshot Photoshop *(Trạng thái: ĐÃ COMMIT LOCAL `fcb4570` — PASS WITH CONDITIONS, opt-in mặc định TẮT)*

Đã commit local độc lập chỉ 8 file P7 (`volume_scan.py`, `worker_daemon.py`, `input_memory.py`, `translation/service.py`, `cli.py`, `Photoshop_Typeset.jsx`, `tests/test_p7_snapshot_scan_ahead.py`, `tests/test_p7_snapshot_jsx.js`) tại SHA `fcb45707276ee3696498708d4469308ef3a1580f` (chưa push remote). Giữ nguyên `snapshotScanAhead` mặc định `false`, `max_items = 1`, ngân sách `128 MiB`, không mở rộng concurrency. Kết quả: **34/34 JS + 582/582 Python PASS**; A/B lát cắt ranh giới cửa sổ Vol 35 (`007.jpg`+`008.jpg` mode L, Photoshop 26.11.7, `n = 3` cặp warm, 0 API tốn phí) giảm **−8,97%** (`26,37 s → 24,01 s`) tại ranh giới *(không diễn giải thành cải thiện toàn pipeline)*, export p95 **+0,31%** *(số liệu sơ bộ với n = 3, chưa đủ độ tin cậy thống kê)*, swap **+0,0 MB**, parity **7/7** (`pixel_max_abs_diff = 0`). Rollback độc lập: `git revert fcb45707276ee3696498708d4469308ef3a1580f`. Xem chi tiết tại [P7_BENCHMARK_REPORT.md](../../implementation/P7_BENCHMARK_REPORT.md).

### P8 · Ghép reference edition có quyền

Bắt đầu với cặp trang do editor khóa và phương án ID/thứ tự làm đối chứng. `alignment_assist.suggest:44` đang OCR crop rồi lấy top-3 **độc lập theo vùng**. Hai vùng có thể cùng chọn một câu. Thử ràng buộc một-một cho trang đã căn, có lựa chọn bỏ trống, tách/gộp đưa về editor. Tái dùng JP hiệu lực cùng revision trước khi OCR lại và E5 local khi đủ RAM. Một cặp xác nhận đúng vị trí vẫn có thể là bản dịch không còn hợp ngữ cảnh. Chỉ bàn giao evidence ứng viên sang P2. Báo đúng/số gợi ý, phủ/số đủ điều kiện, thời gian người dùng, cold RSS và nhầm edition. Thiếu corpus có quyền hoặc nhãn độc lập thì hoãn.

### P9 · Crop theo block trong art_draft

Chỉ mở sau khi P5 tìm được đường infer liên quan và mẫu đủ cho đối chứng. Baseline `clean_refinement.local_inpaint:185` đã crop/tile có context. Thử **một** thay đổi về cách gom glyph theo region trên ảnh nguồn bất biến, giữ scale 1:1, weight, mask và thứ tự composite ngoài phép thử. Đo tổng pixel có padding, số infer, thời gian từng crop, toàn clean, RSS. Đảo thứ tự vùng để bắt ghi đè chéo. So raw/overlay ở 100% và 200%, kiểm nét mặt, đường biên xuyên tile, halo và pixel ngoài mask. Trình kết quả mù cho Terra hoặc designer, nêu rõ ca tốt lẫn xấu. Khi chưa định danh được route 027 B004, chỉ dùng nó cho QA, không gán lỗi cho LaMa hay flat ink.

## Điểm chạy kiểm tra

Các lệnh dưới đây chạy sau khi gói tương ứng được duyệt, từ root MMT. Với Python, ví dụ `.venv/bin/python -m unittest discover -s tests -p 'test_volume_scan.py'`. Với Node, ví dụ `node tests/test_review_lettering.js`. Tên trong bảng đều là test hiện có trong `tests/`. Bổ sung fixture lỗi đặc thù trước khi đổi hành vi.

| Gói | Test nền | Ca phải bổ sung hoặc kiểm native |
|---|---|---|
| H0, P2 | `test_review_lettering.js`, `test_review_style_ui.js`, `test_translation_integrated_edit.py`, `test_translation_lettering.js`, `test_project_lock.py` | Ý định duyệt, lỗi sau từng save, ID mơ hồ, stale, quyết định retry chỉ ghi một lần. Mở lại layer. |
| P1, P7 | `test_volume_timings.js`, `test_volume_scan.py`, `test_resume_checkpoint.js`, `test_save_integrity.js`, `test_worker_daemon.py` | Checkpoint cũ, tài liệu đã sửa, mixed L/RGB, memory pressure, PDF lỗi 014. Chấm pixel và cây layer bằng Photoshop. |
| P3, P6, P8 | `test_visual_ocr.py`, `test_translation_continuity.py`, `test_integrated_review.py`, `test_cast.py`, `test_assist_models.py` | Ba ca OCR âm, nguồn duyệt, split/merge edition, future cutoff, unknown role, thu hồi evidence và leak held-out. |
| P4 | `test_layout_plan_parity.py`, `test_lettering_planner.js`, `test_uniform_font_size.js`, `test_symbol_fallback.js` | Cụm, dấu, line override, glyph bounds và số lần editor chỉnh trên ≥100 bóng. |
| P5, P9 | `test_clean_layers.py`, `test_clean_visibility.js`, `test_flat_ink.py`, `test_tone_screentone.py`, `test_region_layers.js` | Route, quầng, nét nằm trong lỗ, layer ngoài vùng, đảo thứ tự crop, giữ đường sửa tay. |

Mỗi gói bàn giao diff đúng phạm vi, test kết quả thực, phiên bản dữ liệu, số đo A/B có mẫu số, ca thất bại còn lại và cách tắt đã thử. Ghi “chưa đo” nếu thiếu editor, nhãn hoặc phiên Photoshop. Quyết định chuyển khỏi Benchmark dựa trên điều kiện của từng gói trong roadmap.

## Translation V4 Phase 1B · chờ chấm mù

Đã xuất 120 bóng development vào `work/translation_v4_phase1b_dev/` tại baseline 52ff22c. Giao thư mục con editor, giữ key.json cho người tổng hợp. Có 0 phiếu editor. Khi nhận JSON tiến độ, dùng summarize.py theo [hướng dẫn](../../../tools/phase1b/README.md), đọc riêng 27 bóng thuộc nhóm review failed. Mẫu và telemetry có trong [báo cáo Phase 1B](../../implementation/TRANSLATION_V4_BENCHMARK_REPORT.md). [Audit Character Profile](../../implementation/TRANSLATION_V4_CAST_AUDIT.md) ghi rõ giới hạn thời gian của cast và đơn vị thật của glossary. Công cụ đã được nghiệm thu kỹ thuật và commit local độc lập tại mốc dưới đây. Kết luận chất lượng chờ phiếu editor thật.

### Nghiệm thu Phase 1B và audit production · 10/12/2026

**READY FOR HUMAN EVALUATION**. Commit local `912c20e4b7621f33999492a6d2dd718c169a34d1` (cha `52ff22c`) gồm bảy file dưới `tools/phase1b/`, trong đó có hai test sampler. Chưa push. Rollback riêng bằng `git revert 912c20e4b7621f33999492a6d2dd718c169a34d1`. Seed 20261210, mapping A/B, 120 bóng dev và tập held-out 116 bóng đã được đối chiếu. Editor tiếp tục dùng gói đã giao và P2 Pilot hiện có.

[Production Readiness Audit](../../implementation/PRODUCTION_READINESS_AUDIT.md) ghi ba blocker cụ thể của source bundle, điều kiện quyền phân phối, các kiểm tra còn thiếu theo nền tảng và thiết kế Causal Character Memory có provenance/thời gian hiệu lực/duyệt từng nhận định. Profile model auto xác minh 16/16; profile all thiếu AOT tùy chọn trên máy này. Đề xuất memory dừng ở tài liệu. Chờ review audit và bằng chứng từ editor trước khi mở gói tiếp.

### RH1 · Source Bundle Integrity · PASS WITH CONDITIONS

Gói đã xử lý ba blocker kỹ thuật của audit tại baseline `912c20e`. Source allowlist tường minh, split SHA-256 được ghim, P2 và đường tạo dữ liệu tinh chỉnh loại held-out theo policy bắt buộc. ZIP đã đối chiếu 319 member, collection và regression chạy từ thư mục giải nén độc lập. 604 test Python ở dev, 597 ở ZIP, 34 suite JS cùng chapter_dialog đều đạt ở cả hai. [Báo cáo, ZIP, manifest hash và inventory license](../../implementation/RH1_IMPLEMENTATION_REPORT.md).

Trước khi phát hành bên ngoài, cần chủ dự án quyết định quyền phân phối source, rà notice Lilybeta và điều kiện model (đặc biệt xung đột balloon), đồng thời xác nhận Windows native cho phạm vi hỗ trợ định công bố. Phase 1B vẫn READY FOR HUMAN EVALUATION tại commit đã nghiệm thu; P2 Pilot và gói chấm tiếp tục độc lập. RH1 đã commit local độc lập tại `899a184586922ffe7bbeeee50166e8b5573d8ddc`, cha `912c20e4b7621f33999492a6d2dd718c169a34d1`. Commit chứa 12 file implementation, manifest và test. Rollback riêng bằng `git revert 899a184586922ffe7bbeeee50166e8b5573d8ddc`. Chưa push. ZIP đã duyệt khác tree commit ở đúng một member tài liệu là CONTRIBUTING.md, thay đổi local này nằm ngoài phạm vi stage.

### License Resolution và RH2 · 10/12/2026

- **UNRESOLVED** cho cả thương mại và phân phối lại balloon. Chỉ giữ model trong phạm vi nghiên cứu và kiểm thử được phép. ONNX cache khớp bản export ghim. Metadata nhúng ghi AGPL-3.0. HF đổi metadata từ Apache-2.0 sang CC BY-NC 4.0 tại a8625c8, thân card và NOTICE exporter vẫn ghi Apache-2.0. Điều kiện base YOLO11n và phạm vi Manga109 cần xác nhận riêng. [License Resolution Report](../../implementation/LICENSE_RESOLUTION_REPORT.md)
- **RH2 đã nghiệm thu PASS WITH CONDITIONS — macOS Apple Silicon fresh dependency installation verified.** Kiểm trên đúng ZIP RH1 đã nghiệm thu. Hai venv cài mới khớp 8/8 wheel PyPI theo SHA-256. Bộ cài chính thức đạt trong venv thứ ba với bản sao cache, doctor 16/16 và CPU fallback chạy inference thật. Cache All đạt 27/28, thiếu AOT tùy chọn. RH2 chỉ cập nhật tài liệu và bằng chứng. Chưa kiểm tải model từ cache rỗng, cài prerequisite trên máy trắng hoặc Windows native. [Kế hoạch, kết quả và bằng chứng RH2](../../plans/RH2_FRESH_INSTALL_TEST_PLAN.md)

### RH3 và công việc còn lại · chờ review kế hoạch

RH1 đã được nghiệm thu tại `899a184586922ffe7bbeeee50166e8b5573d8ddc`. RH3 đã đối chiếu P1/P3/P4-A/P7, unit/bridge, smoke supervisor và lượt Vol 35 dở dang. Kế hoạch chọn trước Vol 34 (181 ảnh, lịch sử 180 PDF) nếu preflight chứng minh đủ dữ liệu từng stage và giải thích trang chênh lệch. Có 12 kịch bản, tiêu chí đối soát PDF/sidecar/checkpoint/layer native, phép đo P1 và quy tắc replay offline. RH3 đang chờ duyệt kế hoạch trước lần chạy đầu tiên. [RH3 Full-volume Reliability Test Plan](../../plans/RH3_FULL_VOLUME_RELIABILITY_TEST_PLAN.md)

Báo cáo license có dự thảo liên hệ tác giả theo revision/digest và phương án benchmark RT-DETR-v2, SAM ViT-B. Chưa liên hệ, tải hay tích hợp model thay thế. Inventory giữ nguyên P4-B, P5, P6-A/B/C, P8 ghép reference edition và P9 theo roadmap gốc. [License Resolution Report](../../implementation/LICENSE_RESOLUTION_REPORT.md) · [Remaining Work Inventory](REMAINING_WORK_INVENTORY.md)

Dừng sau khi lập kế hoạch để chủ dự án review. P2 Pilot và chấm mù Phase 1B tiếp tục độc lập.

### RH3-A · kiểm kê hoàn tất · preflight BLOCKED

Kế hoạch RH3 và Remaining Work Inventory đã được nghiệm thu. Vol 34 có 181 ảnh/181 page ID và 180 cặp PDF/sidecar. Trang `115.jpg`, ordinal 116, đã có 3 kết quả dịch. Checkpoint ghi lỗi Save a Copy `disk error (-1)`. Kiểm kê còn thấy 10 PDF có `required > mapped`, gồm 104–105 có output lưu trước bản dịch và 170–177 thiếu kết quả cho 51 vùng.

Tìm thấy 83 raw draft, thiếu draft thành công cho 4 nhóm, thiếu raw Integrated Review cho 87 nhóm và thiếu reply provider của Vision OCR trong hồ sơ đã kiểm. Các volume thay thế chưa đủ bằng chứng replay. Dừng ở RH3-A theo cổng đã duyệt. RH3-B–E chờ fixture có provenance và revision khớp. [Báo cáo RH3 và manifest kiểm kê](../../implementation/RH3_IMPLEMENTATION_REPORT.md)

### RH3 · Output Integrity ưu tiên · chờ review

Đã nghiệm thu RH3-A và tiếp tục audit. Tầng A strict replay vẫn BLOCKED. Tầng B có dữ liệu đầu vào cho 173/181 trang Vol 34 hoặc ứng viên toàn volume Vol 27, chờ xác minh sandbox và review trước lượt native. Tầng C đã chạy probe Node/Python nhỏ offline trên HEAD. Đã phân biệt lịch sử 402 rồi xuất draft thiếu chữ với guard ordered chặn 402 trên HEAD. HEAD vẫn cho mapping thiếu vào build và có thể chấp nhận PDF stale nếu count trong checkpoint khớp. Trang 115 là lỗi save lịch sử, nguyên nhân hệ thống chưa được xác minh. [Audit output](../../implementation/RH3_OUTPUT_INTEGRITY_AUDIT.md) · [Coverage theo volume](../../implementation/RH3_STAGE_BOUNDARY_REPLAY_COVERAGE.md)

Chờ review phương án sửa guard và đối soát receipt trong luồng hiện có. Recorder API còn ở mức đề xuất. [Test Plan Output Integrity Gate](../../plans/RH3_OUTPUT_INTEGRITY_GATE_TEST_PLAN.md) · [Kế hoạch RH3 ba tầng](../../plans/RH3_FULL_VOLUME_RELIABILITY_TEST_PLAN.md) · [Recorder](../../plans/RH3_API_REPLAY_RECORDER_PROPOSAL.md)

### RH3 · Output Integrity Gate triển khai và xác minh native

Guard chapter kiểm tập vùng và revision trước build, mở lại file Photoshop và ghi receipt vào sidecar trước checkpoint. Resume giữ artifact stale/legacy/manual edit để đối soát. Preview giữ trạng thái đọc thử. Synthetic và full regression đã qua. Vol 27 preflight đạt 187/187 trang và 967/967 vùng. Smoke native 3/3 PDF verified, sau đó tiếp tục chạy toàn volume từ stage boundary. [Triển khai và kết quả RH3](../../implementation/RH3_IMPLEMENTATION_REPORT.md)

**Kết quả native Vol 27.** Đã xử lý 187/187 trang. Có 110 PDF/sidecar được xác minh, gồm 440 vùng có layer chữ editable và 21 trang pass-through. Có 76 trang cần clean/layout và một trang `086.jpeg` gặp Save a Copy `-1` cả hai lần. 77 trang này giữ pending, 0 output sai được công nhận hoặc nhân đôi. Checkpoint cuối đủ 187 mục. Hồi quy cuối 613 Python, 35 JS và chapter dialog đạt. Gate chờ review trước commit. [Kết quả RH3](../../implementation/RH3_IMPLEMENTATION_REPORT.md) · Telemetry (`work/rh3_vol27_native/verification-summary.json`)

### Output Integrity Gate · PASS WITH CONDITIONS · commit local

Commit `14be67a43c6e43a4a6ef2f785c2a2745d1f1a0f2` chứa 12 file gate, manifest và test đã duyệt. Rollback `git revert 14be67a43c6e43a4a6ef2f785c2a2745d1f1a0f2`. RH3 toàn phần còn 77 trang pending trong lượt Vol 27. Sau commit chỉ thực hiện audit và reproduction trong sandbox. [Báo cáo RH3](../../implementation/RH3_IMPLEMENTATION_REPORT.md)

**Audit sau commit hoàn tất.** 76/76 trang clean/layout tái lập, 100 vùng có nguyên nhân chặn trên 521 vùng được kiểm. Nhóm lớn nhất là geometry/ink clipping, sau đó review_only và min-size. Vol 27/086 tái lập lỗi save; đối chứng riêng hai viền trắng art inpaint giữ được PDF editable. Memory warm cho thấy swap/footprint thay đổi theo cửa sổ mà chưa đủ căn cứ đổi lifecycle. RH3 toàn phần chưa nghiệm thu. Dừng cho review, ưu tiên phạm vi P5 và đối chứng native 086 sau khi có duyệt. [Manual intervention](../../implementation/RH3_MANUAL_INTERVENTION_AUDIT.md) · [Native export](../../implementation/RH3_NATIVE_EXPORT_FAILURE_REPORT.md) · [Memory profiling](../../implementation/RH3_MEMORY_PROFILING_REPORT.md)

### P5 · Ink clipping · test plan chờ review

Output Integrity Gate tại `14be67a43c6e43a4a6ef2f785c2a2745d1f1a0f2` và ba báo cáo audit đã được nghiệm thu. Probe baseline cục bộ tái lập alpha hậu guard của 38/38 vùng. Phép cắt theo `safe` giải thích toàn bộ pixel tối bị cắt ở 24 vùng, một phần ở 6, còn 8 ngoài cả miền hàng chưa trim. Ảnh mẫu có cả nét chữ và nét tranh bị đưa vào seed, nên đề nghị dùng component neo theo ink cùng miền clean độc lập với lettering và giữ review khi thiếu bằng chứng. Đã khóa 21 trang development và 12 validation, gồm 17 và 11 trang clip-only. [P5 Test Plan](../../plans/P5_INK_CLIPPING_ADAPTIVE_MASK_TEST_PLAN.md) · Số đo từng vùng (`work/p5_gate_preflight_14be67a/baseline-per-region.csv`)

### RH3 · Native export 086 · test plan chờ review

Hai bước build và relayout dùng chung helper ghi `Lefx` cho vùng art inpaint. Kế hoạch tách effect từng layer, kiểm descriptor/target, mode, pixel và native reopen trên 086 cùng các đối chứng. Giữ viền và layer chữ editable là điều kiện nghiệm thu. Phạm vi sửa và rollback độc lập với P5. Tái lập lỗi cùng nguyên nhân trên 115 Vol 34 vẫn mở. [Native Export 086 Test Plan](../../plans/RH3_NATIVE_EXPORT_086_BUGFIX_TEST_PLAN.md)

Hai test plan chờ review trước khi sửa code. RH3 toàn phần chưa nghiệm thu, Vol 27 ở **110/187 PDF verified**, Strict Provider Replay **BLOCKED**. Chỉ chạy targeted và full regression/native benchmark sau khi có bản vá được duyệt để kiểm. Lượt toàn volume cần thuật toán freeze và review. [Trạng thái RH3](../../implementation/RH3_IMPLEMENTATION_REPORT.md)

### P5 · ink clipping · bản sửa chờ review

Component proof giữ nguyên guard và shape dàn chữ. Development 24 → 22 vùng clip. Hai trang 060 và 182 qua publish native từ pending sang verified trong sandbox. Đã kiểm đủ 12/12 trang validation bằng Photoshop ở cả hai arm CPU. Cả 12 vẫn pending với 14 vùng clip và 0 pixel overlay khác biệt. Sáu negative control đã từng xuất giữ trạng thái verified. Tập validation không dùng để tune. Patch Python riêng và có thể reverse độc lập. [P5 Implementation Report](../../implementation/P5_IMPLEMENTATION_REPORT.md)

### RH3 · Native Export 086 · bản sửa chờ review

B003 một mình tái lập Save a Copy −1 với stroke trực tiếp 4 px. Viền native gắn vào nhóm Normal giúp 086 lưu và mở lại thành công **3/3**, đủ sáu layer chữ, receipt verified và 0 pixel khác biệt so với canvas có viền 4 px ban đầu. Ba trang đối chứng cùng đường effect cũng khớp pixel với PDF baseline. Đã thử sửa nội dung, font, vị trí và mở lại. Cả hai patch qua 615 test Python, 36 script JS và rollback độc lập về baseline trong thư mục tạm. [Native Export 086 Implementation Report](../../implementation/RH3_NATIVE_EXPORT_086_IMPLEMENTATION_REPORT.md)

Cả hai patch chưa stage hoặc commit. RH3 toàn phần chưa nghiệm thu. Mốc lịch sử Vol 27 **110/187 PDF verified** giữ nguyên, kết quả mới chỉ thuộc các sandbox subset riêng. Strict Provider Replay vẫn **BLOCKED**.

## Review mã nguồn trước khi commit P5 và 086

P5 ở trạng thái **experimental, tắt mặc định**. Chỉ request clean `art_draft` có `experimental_p5: true` mới bật thử nghiệm cho lượt đó. Trên 38 vùng đã khóa, guard mặc định khớp baseline, guard bật khớp candidate đã freeze. Hai trang development phục hồi, validation 0/12, trang 182 chờ editor. Patch mới đã qua 617 test Python, 36 script JS và thử rollback từng gói khi gói kia còn hiện diện. [Diff, bằng chứng bật/tắt và rollback P5](../../implementation/P5_IMPLEMENTATION_REPORT.md)

086 là ứng viên nghiệm thu kỹ thuật trên fixture và đối chứng đã thử. Reopen 086 thành công 3/3 với sáu layer chữ editable và viền trắng 4 px. Với nhóm viền có sẵn, helper nhận diện theo tên và chưa xác minh lại effect đã bị người dùng xóa. Nguyên nhân lịch sử của 115.jpg Vol 34 còn mở. Dừng trước commit. RH3 toàn phần chưa nghiệm thu, Vol 27 giữ mốc 110/187, Strict Provider Replay **BLOCKED**. [Diff, điều kiện và rollback 086](../../implementation/RH3_NATIVE_EXPORT_086_IMPLEMENTATION_REPORT.md)

## Review cuối ngày 11/12/2026

**086 đủ điều kiện nghiệm thu kỹ thuật trong phạm vi fixture Vol 27/086 đã thử. P5 vẫn experimental, OFF mặc định.** HEAD được đọc lại là `14be67a43c6e43a4a6ef2f785c2a2745d1f1a0f2`, nhánh main ahead 22 so với tracking ref local, index trống. Diff P5 trùng patch cũ từng byte. So với patch 086 cũ, working tree khi tiếp quản đã tiến thêm ở core, mock descriptor và regression H0 relayout. Các sửa local đã đọc effect native, nhưng vẫn chấp nhận mọi kích thước/opacity dương. Báo cáo lịch sử chỉ nói đến nhận diện theo tên. Không xác định tác giả của phần chênh này. Giữ nguyên các sửa có sẵn trong CONTRIBUTING, prompts, qa và các thư mục docs.

### Native Export 086

Helper đọc stroke theo layer ID, kiểm trạng thái enable/visibility, Outside, Solid Color, Normal, trắng, 100% opacity và kích thước pixel do build/relayout truyền vào. Sai thông số thì ghi và đọc lại, thất bại thì trả lỗi. Dung sai kích thước 0,001 px cho giá trị không nguyên. Khi điều tra native, Photoshop trả scale tổng của effect 416,67% ở fixture 300 DPI trong khi FrFX có size đúng 4 px và composite đúng baseline. Vì vậy kiểm đơn vị và giá trị trên chính FrFX. Regression JS bao phủ missing, disabled, màu/style/blend/fill/opacity/size sai, 3,99 px, size theo chiều rộng trang, hide-effects, relayout và ghi không có tác dụng.

Trên bản sao PDF 086 trong Photoshop 26.11.7, thử tạo nhóm mới từ B003, tạo nhóm cùng tên thiếu effect, vô hiệu hóa stroke, đổi size thành 3 px, thay layer chữ trong cùng nhóm rồi lưu và mở lại. B003 phục hồi đúng viền, B002 giữ viền. Sáu layer chữ editable, hai stroke 4 px và 0 pixel khác trên 3000×4320 so với baseline native. Trong lần dựng harness, lệnh Delete effect bị Photoshop từ chối và ghi descriptor rỗng giữ nguyên stroke. Fixture cuối dùng nhóm mới cùng tên để tạo trạng thái thật sự thiếu effect và xác minh trạng thái hỏng trước mỗi repair. Phép thử mới bắt đầu từ PDF đã publish. Ba lượt build từ stage boundary, receipt và ba đối chứng trong báo cáo 086 là bằng chứng của phiên trước. Luồng lệnh reviewRelayout đầy đủ có regression JS, thao tác thay layer và round-trip PDF có bằng chứng native. Probe (`work/review_086_p5_dec11/check-native.jsx`) · Native và pixel (`work/review_086_p5_dec11/native-result.json`)

### P5 và regression

Replay CPU với cờ bỏ trống khớp HEAD, với cờ true khớp bản freeze trên 33/33 trang, 38 vùng, cả overlay và metadata guard. Bốn clean RPC của 060 và đối chứng 008 khớp toàn bộ overlay và quyết định đã ghi. Regression qua dispatch xen kẽ request mặc định/bật/tắt, từ chối kiểu sai, preview và engine khác, ép lỗi detector/component proof và kiểm rollback về clip/review. Photoshop không gửi cờ. Kết quả mới kết thúc tại clean. Native lịch sử chỉ phục hồi 060 và 182 ở development, 0/12 trang validation cải thiện, 36/38 vùng còn pending. Để xét mở rộng cần lợi ích trên dữ liệu độc lập và editor QA về quầng sáng 182, nhận dạng glyph so với nét tranh và độ an toàn của vùng sửa. Guard A/B (`work/review_086_p5_dec11/guard-parity.json`) · Clean RPC (`work/review_086_p5_dec11/clean-rpc.json`)

Bộ đầy đủ tại working tree cuối đạt 617/617 Python và 36/36 script JS, exit 0. Từ archive HEAD sạch, áp P5 → 086 và 086 → P5, gỡ gói áp đầu tiên khi gói thứ hai còn hoạt động, sau đó gỡ nốt. Hash mười file đúng ở cả tám bước, từng trạng thái riêng đạt 46 test Python P5 hoặc 4 script JS 086. Python (`work/review_086_p5_dec11/python.log`) · JS (`work/review_086_p5_dec11/js.log`) · Ma trận cuối (`work/review_086_p5_dec11/rollback-matrix.json`)

### Hai commit đề xuất

1. `fix(photoshop): verify and restore native grayscale export strokes` — Photoshop_Typeset.jsx, scripts/core.jsxinc, tests/test_chapter_output_names.js, tests/test_clean_visibility.js, tests/test_h0_review_intent.js. Patch 086 hiện tại (`work/review_086_p5_dec11/native-export-086.patch`), SHA-256 `09d8c3aadde570440e3c4723dabf641779dabbc7d63a6bde9cae136636a53da6`.
2. `feat(clean): gate experimental P5 ink recovery per art_draft request` — manga_ai/cli.py, manga_ai/engines/__init__.py, manga_ai/clean_layers.py, manga_ai/flat_ink.py, tests/test_flat_ink.py. Patch P5 (`work/p5_review_14be67a/p5-experimental.patch`), SHA-256 `523d9d98b4af297f9af514e81e32e481bb5f7aa74c7838c1516fdb995d6e6012`.

Các diff trên dành cho code và test. Handoff và báo cáo nằm trong cây tài liệu local. Đã kiểm tra reverse --check cả hai patch trên working tree và chỉ thực hiện rollback trên bản sao tạm.

### Blocker RH3

Mốc full-volume vẫn là 110/187 verified và 77 pending (76 clean/layout, một lỗi export 086 lịch sử). Bước kỹ thuật có thể tiếp tục từ audit 76/76 trang gồm preflight 23 vùng min-size, phân tích proof bị từ chối và lập crop cho editor. Trong 100 vùng chặn, các nhóm giao nhau gồm 38 clip, 31 review_only, 23 min-size, 9 thiếu proof/mask hợp lệ, 2 chưa phân biệt nét/chữ, 1 auto-clean chưa xác nhận. Editor cần chốt câu/khung/style cho vùng chật, xử lý route review_only và xác nhận chất lượng crop. Cần replay cả volume trên bản freeze để thay mốc 110/187. Strict Provider Replay **BLOCKED** do thiếu raw draft/review/Vision cho các request thực tế có provenance, payload và source revision tương ứng. Vol 34 còn thiếu mapping 51 vùng trang 170–177. Save a Copy −1 ở 115.jpg chưa tái lập, nguyên nhân còn mở. RH3 toàn phần chưa nghiệm thu. [Audit vùng](../../implementation/RH3_MANUAL_INTERVENTION_AUDIT.md) · [Coverage và dữ liệu provider](../../implementation/RH3_IMPLEMENTATION_REPORT.md)


## Overnight V5/V6 · 11/12/2026

Nhánh local `codex/mmt-overnight` ở `c87697da2562951934c10ea04cb4b461e430d0a4`, tách từ `08ce32f14f6e1ef1dc8c68fc208272555f070222`. Main và remote không đổi. Worktree riêng giữ code, tests và bảy báo cáo. Báo cáo overnight (cục bộ) · Commit và rollback (cục bộ)

- P6-A/B/C có SQLite phụ trợ, truy xuất causal và opt-in V4. Draft/Review dùng chung snapshot. Đợt này xác minh tên, thuật ngữ, xưng hô có hướng, thời gian, edition, stale cache và fallback trên fixture synthetic. Mặc định tắt. HUMAN_REVIEW_REQUIRED cho production và chất lượng thật.
- P8 matcher, pre-scan causal, adapter local loopback và replay harness đã có source/test. P8 thiếu corpus reference có quyền. Local LLM còn MODEL_REQUIRED. E5 thử CPU đạt top-1 3/3 trên query tổng hợp. Candidate P9 giảm một lượt infer, nhưng MAE screentone tăng nên giữ engine hiện tại.
- Worktree 647 Python + 37 JS. ZIP 340 file, hash từng mục khớp, bản giải nén 640 Python + 37 JS theo phạm vi release. Hai module chỉ của benchmark dev chạy ở worktree. Đợt này không xác minh fresh model download, Windows native hay macOS hoàn toàn trắng.
- Strict Provider Replay BLOCKED. RH3 vẫn 110/187 verified lịch sử, có thêm regression tiến trình con thoát giữa SQLite transaction. Native fault và full volume chưa nghiệm thu. P5 experimental giữ hiện trạng. P4-A, P7, P2/Phase 1B, held-out và local edits được bảo toàn. API dịch trả phí 0.


## Post-Overnight Integration / RC · 11/12/2026

Audit 11 commit overnight từ `08ce32f` đến `c87697d` hoàn tất. Local HEAD `2e47281e68f6765dc50678bd0db2379eed9316f3`, main vẫn `08ce32f`. Chưa merge/push. Báo cáo audit (cục bộ) · Trạng thái RC và stack đề xuất (cục bộ) · Hướng dẫn editor (cục bộ)

- Sửa nguồn P6/backup/publish tại `cc5950b`, provenance pre-scan tại `e923228`, recorder tại `00d862d`, lỗi HTTP tại `1cd5de0` và bổ sung regression tại `bd76173`. Binding P6 schema 2, opt-in. Đối chứng P6 off giữ payload, output và draft cache do main tạo.
- Worktree 660 Python + 37 JS. Source ZIP 341 file có SHA từng mục khớp. Bản giải nén 653 Python + 37 JS. Cả bảy test dev-only chạy trong worktree. Stack đề xuất áp thử detached 659 Python + 37 JS.
- P2 Pilot, Phase 1B, P6/P8 chờ editor. Local LLM MODEL_REQUIRED. Strict Provider Replay BLOCKED. Không chạy Photoshop native trong audit này. RH3 giữ 110/187 verified lịch sử. P5/P7 tắt mặc định, P4-A freeze và P9 candidate không promote.

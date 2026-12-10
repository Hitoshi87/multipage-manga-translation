# MMT · Master Requirements Checklist

Mốc main `08ce32f`, nhánh local `codex/mmt-overnight`. Cột bằng chứng phân biệt regression, mẫu tổng hợp, native lịch sử và nghiệm thu editor. Với commit đã tích hợp, rollback là đánh giá `git revert <SHA>` trên nhánh thử trước khi áp dụng cho hệ thống đang vận hành. Chưa có commit được thể hiện bằng dấu —. [Quy trình rollback gói đợt này](MMT_RELEASE_CANDIDATE_MANIFEST.md)

| ID và yêu cầu | Nguồn và cách áp dụng | File, commit | Test, benchmark và điều kiện | Trạng thái và việc còn lại |
|---|---|---|---|---|
| H0 · tách duyệt nghĩa và dàn lại layer | MMT tự triển khai, đối chiếu review region | `Photoshop_Typeset.jsx`, `a018489` | `test_h0_approval_contract.py`, `test_h0_review_intent.js`. Dàn lại không thay editor approval. | PASS WITH CONDITIONS, tiếp tục xem Pilot. |
| WP0 · offline evaluation và held-out | MMT | `tools/eval_gold.py`, `tools/eval_pages.json`, `e95ed6e` | `test_translation_eval_gold.py`. Giữ split, seed và revision. | IMPLEMENTED. Phase 1B vẫn chờ người chấm. |
| WP1 · retry Integrated Review từ draft | MMT | `translation/service.py`, `continuity.py`, `6f5cc14` | `test_translation_rereview_failed.py`. Giữ draft và provenance khi lỗi. | UNIT_TEST_PASS. |
| WP2 · xử lý vùng không thoại | MMT | `translation/dialogue.py`, `service.py`, `0ae94c7` | `test_translation_no_dialogue.py`. Bảo vệ OCR có thật và quyết định người dùng. | UNIT_TEST_PASS. |
| WP3 · nhất quán thuật ngữ/xưng hô và QA | MMT | `translation/qa.py`, `dialogue.py`, `89717f5` | `test_translation_qa_warnings.py` và regression hội thoại. | UNIT_TEST_PASS, chất lượng thật chờ Phase 1B. |
| WP4a · rà ngữ nghĩa và lời thoại | MMT, đối chiếu workflow editor | `translation/continuity.py`, `501d5cd` | `test_translation_integrated_edit.py`. Mock 116 bóng gồm 41 câu đối chiếu chỉ đo pipeline. | HUMAN_REVIEW_REQUIRED cho chất lượng. |
| WP4b · Adaptive Review | MMT | — | Phân tích false skip theo phân nhóm đã chấm mù. Tỷ lệ câu được sửa không đủ làm tiêu chí. | BLOCKED by P2/Phase 1B. |
| WP5 · ngân hàng mẫu văn phong | MMT, đối chiếu retrieval văn phong MangaT | `tools/build_style_bank.py`, `4c9129b` | `test_translation_style_bank.py`. Bảo toàn provenance/corpus eligibility. | IMPLEMENTED. Tách style bank khỏi knowledge theo truyện. |
| WP6 · cast theo mốc truyện | Lilyzono/MangaT, tự triển khai | `translation/cast.py`, `scene_context.py`, `2d62467` cho prototype | `test_scene_context.py`. Evidence hợp lệ, unknown khi thiếu gán vai, chặn spoiler. | SYNTHETIC_VALIDATED cho reconciliation. Attribution thật còn mở. |
| WP7 · đồng bộ sửa tay | Lilybeta review, MMT triển khai P2 | `feedback_importer.py`, `c565336`, `4f462b4` | `test_p2_feedback_importer.py`. Duyệt có chủ ý và kiểm revision. | WORKFLOW IMPLEMENTED, Pilot chờ editor. |
| WP8 · font và char budget | MMT | `layout_plan.py` baseline, — cho thay đổi mới | P4-A freeze. Budget mới cần native bounds và bằng chứng khả năng đọc. | DEFERRED. |
| SP0 · telemetry và pause 402 | MMT | `translation/autopilot.py`, `photoshop_supervisor.py`, `7364618` | `test_autopilot.py`, `test_volume_timings.js`. Tiếp tục giữ retry budget. | UNIT_TEST_PASS. |
| SP1 · giảm OCR, clean thừa | MMT | `engine_art_draft.py`, `baberu_ocr.py`, `0d1a1c4` | Regression OCR/clean và nguồn P3 trên Vol 35. | IMPLEMENTED. Giữ điều kiện local OCR và fallback. |
| SP2 · cửa sổ dịch tách lô Photoshop | MMT | `photoshop_supervisor.py`, `a68a9c5` | `test_autopilot.py`, kiểm thứ tự và tiếp tục giữa cửa sổ. | IMPLEMENTED. |
| SP3 · chuẩn bị JPEG RGB | MangaT queue, tự triển khai | `volume_scan.py`, `2846331` | `test_volume_scan.py`. JPEG L giữ snapshot Photoshop. | PASS WITH CONDITIONS. |
| SP4 · tối ưu tiếp sau đo | MMT | — | Mở khi stage telemetry cho thấy cơ hội và có đối chứng chất lượng. | DEFERRED. Giữ concurrency. |
| P00 · parity ảnh L/RGB | MMT | `test_volume_scan.py`, `3ea1760` | Regression lô trộn và checkpoint L cũ. | ALREADY VERIFIED ở baseline. |
| P1 · đo stage và vòng đời | MMT | `perf_trace.py`, `050c685` | `test_p1_perf_trace.py`. Opt-in, không thay pipeline. | PASS kỹ thuật. Còn cần tách footprint/scratch ở phiên clean. |
| P2-A/B và Pilot · feedback thật | Lilybeta, thích ứng riêng | `feedback_importer.py`, `c565336`, `4f462b4` | 25 ứng viên Pilot. Xác minh nguồn, approval và xung đột. | HUMAN_REVIEW_REQUIRED. |
| Phase 1B · chất lượng V4 | MMT | `tools/phase1b/`, `912c20e` | 120 development, 116 held-out. Không thay seed hay mapping A/B. | READY FOR HUMAN EVALUATION. |
| P3 · OCR đúng nguồn và chọn Vision | MMT | `translation/evidence.py`, `grouping.py`, `ef5e963` | `test_p3_ocr_audit.py`. Vol 35 142 → 31 đủ điều kiện, giữ 6 lỗi quan trọng đã biết. | PASS WITH CONDITIONS. |
| P4-A · typography Việt/native | Kế thừa MIT Lilybeta có chọn lọc | `layout_plan.py`, planner JSX, `52ff22c` | 118/118 parity, 229/230 placement, 7 PDF native giữ editable trong mẫu. | PASS WITH CONDITIONS, freeze. |
| P4-B · tăng tốc typeset | MMT | Candidate cache ở sandbox, — | Giảm 0,33% trung vị ở ba cặp warm, yêu cầu gốc ≥20% với parity. | DEFERRED. Có 23 vùng min-size cần xử lý theo bộ mẫu riêng. |
| P5 · Adaptive Mask Refinement | MMT và Lilybeta | `clean_refinement.py`, `6df2e05` | 2 trang development, 0/12 validation, 36/38 vùng chặn. Giữ guard và đối chứng pixel. | EXPERIMENTAL, mặc định tắt. Cần validation mới cũng như editor kiểm vệt sáng 182. |
| P6-A · SQLite evidence | MangaT, tự triển khai độc lập | `translation/series_memory.py`, `125b9e7` | Đề xuất/duyệt/thu hồi, idempotence, backup/restore, held-out và transaction. | SYNTHETIC_VALIDATED, cần workflow editor cho evidence thật. |
| P6-B · causal memory | MangaT/Lilyzono | `series_memory.py`, `6eee0d8`, `956cc7c` | Scope, revision, cutoff, effective interval, xưng hô hai chiều. Synthetic 4/4 fact mong đợi, 0 fact ngoài phạm vi. | HUMAN_REVIEW_REQUIRED. |
| P6-C · opt-in V4 | MMT | `series_context.py`, `service.py`, `37b7d98` | `test_series_context.py`. Cùng snapshot, cache/revocation, fallback và giới hạn input. | UNIT_TEST_PASS, mặc định tắt. Chưa có quyền publish production. |
| P7 · scan-ahead | MangaT, MMT bounded snapshot | `volume_scan.py`, `fcb4570` | Giới hạn một mục và 128 MiB ảnh, lợi ích 8,97% ở phép đo hiện có. | PASS WITH CONDITIONS, mặc định tắt. |
| P8 · candidate reference edition | Lilybeta và MangaT | `reference_alignment.py`, `328bdb3` | `test_reference_alignment.py`. One-to-one, unmatched, duplicate, stale revisions, edition. | SYNTHETIC_VALIDATED. Corpus có quyền và giao diện P2 còn thiếu. |
| P9 · crop/inpaint theo block | MangaT Runtime, khoanh thử độc lập | `scripts/benchmark_inpaint_blocks.py`, `6d71c33` | CPU cùng LaMa. Hai lượt → một, nhưng sai số screentone tăng. | EXPERIMENTAL. Giữ crop hiện tại, chưa đạt gate chất lượng. |
| RH1 · source bundle | MMT | `held_out.py`, `scripts/build_source_bundle.py`, `899a184` | Manifest, SHA-256, allowlist, đường dẫn/symlink và regression từ ZIP giải nén. | PASS WITH CONDITIONS. Giữ license riêng theo artifact. |
| RH2 · fresh installation Apple Silicon | MMT | Tài liệu RH2; — implementation | Hai venv 8/8 wheel, venv thứ ba installer Auto, cache 16/16, All 27/28, CPU fallback. | PASS WITH CONDITIONS. Fresh weights, clean-machine, Windows native còn thiếu. |
| RH3 · output integrity và recovery | MMT | Output gate `14be67a`, stroke `d804519`, SQLite crash test `57c1e87` | Regression gate, lost ACK, disk write và stale; 110/187 PDF verified trong lượt Vol 27 cũ. | RH3 toàn phần chưa nghiệm thu. Native fault và full-volume vẫn yêu cầu. |
| Replay Recorder | MMT | `translation/replay_fixture.py`, `307dd68` | Request digest, payload opt-in, redaction, budget, retention và synthetic isolation. | UNIT_TEST_PASS. Strict Provider Replay BLOCKED. |
| Local LLM | Lilyzono, adapter MMT | `translation/local_provider.py`, `4b8ada0` | `test_local_provider.py`. V4 dispatch, listing, SSE, cancel, loopback. | MODEL_REQUIRED. Đo quality/runtime sau khi có checkpoint phù hợp. |

[Ma trận kế thừa](MMT_TECHNOLOGY_INHERITANCE_MATRIX.md) · [Điều kiện nghiệm thu](MMT_PRODUCTION_ACCEPTANCE_CHECKLIST.md)

## Post-Overnight integration · 11/12/2026

- P6 khắc phục thay nguồn cùng OCR hash, binding malformed, race khi publish và restore backup legacy. Binding opt-in dùng schema 2. P6 tắt được đối chứng với main bằng cùng request, output và draft signature. Context/translation quality vẫn **HUMAN_REVIEW_REQUIRED**.
- P8 và pre-scan ở mức API. P8 chưa có P2 handoff. Audit xác nhận P2 từ chối trực tiếp candidate P8 và `record_only` giữ nguyên P6 revision. Pre-scan yêu cầu revision trên toàn bộ evidence.
- Recorder từ chối JSON trùng khóa và metadata có credential đã khai báo. Strict Provider Replay **BLOCKED**. Local HTTP fix đã qua TCP smoke synthetic, Local LLM **MODEL_REQUIRED**.
- Worktree **660 Python + 37 JS**, source ZIP **341 file** khớp manifest và **653 Python + 37 JS** khi giải nén. Stack đề xuất kiểm thử độc lập **659 Python + 37 JS**. Native Windows và Photoshop integration mới chưa xác minh. P5/P7 tắt theo mặc định, P4-A freeze, P9 giữ thử nghiệm thất bại.
- Chưa có quyết định merge/push, kích hoạt mặc định hay production acceptance. [Báo cáo RC](MMT_FINAL_INTEGRATION_REPORT.md) · [Thứ tự commit](MMT_RELEASE_CANDIDATE_MANIFEST.md) · [Hướng dẫn editor](MMT_EDITOR_EVALUATION_WORKFLOW.md)


## Release Candidate Integration

- Nhánh `codex/mmt-final-integration` áp đúng 14 commit đã duyệt. Thêm review offline P6/P8, bộ development nguyên bản và form benchmark, giữ P6 mặc định tắt. P6 có 8 đề xuất chưa duyệt, 11 ca context; P8 có hàng chờ candidate để kiểm.
- Worktree 662 Python + 37 JS. Source ZIP 342 entry, 655 Python + 37 JS. Không có test skip hoặc lỗi import. P9 vắng đúng một test so với audit do không mang theo harness.
- Native snapshot, manual region clean và translation replay đạt trên fixture tổng hợp. Export timeout trong phiên Photoshop, nên receipt, resume xuất và manual edit preservation native tiếp tục chờ chứng cứ. Không chạy lại full-volume.
- P2/Phase 1B và P6/P8 thật cần editor. Local LLM MODEL_REQUIRED; Strict Provider Replay BLOCKED; P4-A freeze, P5/P7 mặc định tắt, P9 không promote.

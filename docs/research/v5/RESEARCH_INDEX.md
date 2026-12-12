# MMT V5 — Chỉ mục nguồn nghiên cứu

Mốc dòng MMT theo `3ea1760`. Mốc đối thủ theo commit local đã ghim bên dưới. Baseline, số đo và các kết luận audit cần cập nhật nằm trong [MMT_BASELINE.md](MMT_BASELINE.md).

## Hệ thống MMT

| Hệ thống | Điểm vào và bằng chứng | Phiên |
|---|---|---|
| Photoshop, batch, resume | `Photoshop_Typeset.jsx:925 runVolume`, `:1198 runStreamingVolume` · `scripts/core.jsxinc:165 request`, `:237 snapshot` · `manga_ai/photoshop_supervisor.py:288 run_job`. Test `test_volume_timings.js`, `test_resume_checkpoint.js`, `test_photoshop_supervisor.py`. | R01 |
| RPC, cache, an toàn nguồn | `manga_ai/cli.py:49 dispatch`, `worker_daemon.py:189 after_dispatch`, `:204 scan_and_ocr_batch`, `:219 with_scan_ahead` · `volume_scan.py:38 _native_jpeg_size`, `:79 stage`, `:126 publish` · `project_lock.py:13 project_lock`. Test `test_volume_scan.py`. | R01 |
| OCR, bố cục và tọa độ | `manga_ai/engine.py:261 _cached_ocr_reader`, `:467 analyse`, `:550` chọn cache · `baberu_ocr.py:28 sessions` · `coordinates.py:8 analysis_image`, `:15 project_box` · `magi_layout.py:59 model`, `:98 panels`. Test `test_baberu_cache.py`, `test_assist_models.py`. | R01, R03 |
| Vision theo vùng | `manga_ai/translation/service.py:385 visual_ocr_batch` · `vision.py:55 focused_plan`, `:69 _numbered_outlines`, `:132 image_parts`. MMT đã có hình đánh số cho luồng Vision phù hợp. Test `test_visual_ocr.py`. | R03 |
| Clean và layer vùng | `manga_ai/engines/__init__.py:37 run_engine` · `engine_1107.py:25 render` · `engine_art_draft.py:54 render`, `:87` flat ink, `:122` tone · `model_preview.py:40 lama_session`, `:99 detailed_mask` · `flat_ink.py:8 flat_ink_mask` · `tone_screentone.py:66 restore_gradient`, `:123 restore_screentone` · `clean_layers.py:147 protect_opaque_balloons`. Test `test_flat_ink.py`, `test_tone_screentone.py`, `test_clean_visibility.js`. | R03 |
| Translation, revision và context | `manga_ai/translation/service.py:51 unsafe_cast_snapshot`, `:72 same_source`, `:95 load`, `:105 save`, `:177 index_page`, `:776 run_group` · `grouping.py:22 payload_for_group` · `continuity.py:26 dialogue_memory`, `:65 memory_is_current`, `:129 review` · `autopilot.py:23 classify_error`. Test `test_translation_continuity.py`, `test_integrated_review.py`. | R02, R04 |
| QA và feedback đã duyệt | `manga_ai/translation/prompts.py:66 compose` · `qa.py:60 validate_response`, `:145 qa_warnings` theo file trong HEAD · `service.py:1251 accept`, `:1280 approve_lettering`, `:1298 export_mapping` · `Photoshop_Typeset.jsx:1355 reviewRelayout` · `manga_ai/report.py:312 review_queue`. | R04 |
| Dàn chữ, xuất và repair | `Photoshop_Typeset.jsx:735 build`, `:873` timer tổng · `scripts/core.jsxinc:618 addBubbleText`, `:1228 pdfSaveOptions`, `:1319 hideUncleanedText`, `:1331 saveCopy` · `scripts/repair.jsxinc:359 runFolder`, `:473 runAddress`. Test `test_region_layers.js`, `test_save_integrity.js`. | R01, R04 |

## Nguồn đối chiếu và giấy phép

Ba clone trong audit_repos (cục bộ) đọc được và có working tree sạch. SHA và giấy phép dưới đây xác minh từ clone. Trang kho công khai truy cập được, nhưng lịch sử commit và API GitHub không trả dữ liệu trong công cụ web, còn `git ls-remote` bị chặn ở bước phân giải DNS. SHA được dùng làm mốc nghiên cứu local, upstream HEAD chưa xác minh.

| Nguồn | Thành phần và giấy phép | Hướng nghiên cứu sơ bộ |
|---|---|---|
| [MMT](https://github.com/Hitoshi87/multipage-manga-translation) · `3ea1760` | Không thấy giấy phép cấp kho ở root. Điều khoản model và tài sản nằm riêng. Baberu Apache-2.0, E5 MIT, CTD ONNX GPL-3.0 theo notice, MAGI có giới hạn mục đích sử dụng, Koharu có điều khoản riêng. [Model notice](../../../models/NOTICE.md) · [Font](../../../assets/fonts/README.md). | **Adopt** các contract revision, checkpoint và layer đang dùng làm chuẩn V5. |
| [MangaT](https://github.com/TaiThanDen/MangaT) · `918c65f1476246a53948e5ae109d0167ad12d8f5` (09/12) | `LICENSE` và `NOTICE:3–7` áp dụng Apache-2.0 cho tài liệu/công cụ top-level gốc. Qt runtime, companion và native host trong `runtime/` theo GPL-3.0. Các icon Fluent và thư viện UI đóng kèm có LICENSE MIT riêng. | **Adapt** ý tưởng ranh giới anti-spoiler và provenance bằng triển khai phù hợp MMT. |
| [MangaT Runtime](https://github.com/TaiThanDen/manga-translator-ui) · `aded1be44034ea1d553beb5de709c15b6939ffe5` (08/12) | `LICENSE.txt` GPL-3.0. `desktop_qt_ui/ui/icons/LICENSE_FLUENT_UI_SYSTEM_ICONS.txt` và `desktop_qt_ui/ui/libraries_dev/LICENSE` là MIT cho tài sản được nêu. Giấy phép từng weight, font và dependency chưa chốt. | **Benchmark** ý tưởng trên fixture MMT. **Defer** nhập code GPL vào bản phân phối cho tới khi có quyết định về điều khoản và cách tích hợp. |
| [Lilybeta](https://github.com/surinatheworld/lilybeta) · `3f75b9beb63bc6e1586aee06aea3c8c88e454f5d` (28/11) | Code theo `LICENSE` MIT. `docs/model-licenses/` tách MiniLM Apache-2.0, E5 MIT, PP-OCRv5 Apache-2.0 và NLLB-200 distilled 600M CC BY-NC 4.0 cho cả nguồn weight dùng trong bản int8 đã nêu. [MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) · [E5](https://huggingface.co/intfloat/multilingual-e5-small) · [NLLB](https://huggingface.co/facebook/nllb-200-distilled-600M). | **Benchmark** screentone, xác nhận provenance và font fallback. Giữ notice nếu tái sử dụng mã MIT. **Defer** NLLB cho tích hợp cần sử dụng thương mại. |
| [Lilyzono Web](https://lilyzono.pages.dev/) · quan sát 10/12 | Giao diện công khai có Reader, Studio, LZP/PSD, sổ tay xưng hô và tùy chọn model chạy trình duyệt. Chưa xác minh source, commit, giấy phép bundle hay quyền sử dụng từng checkpoint. Bản Photoshop cục bộ `Lilyzono` không có Git và chưa có căn cứ để ghép với lần triển khai web. | **Adapt** ý tưởng UX quan sát được. **Defer** tái sử dụng mã, bundle hoặc model khi chưa có nguồn và điều khoản. |

### Điểm đọc lại theo phiên

- **R02 · Prototype MangaT.** Ở `918c65f`, `runtime/desktop_qt_ui/mangat_store.py:147–217` chứa bảng memory, provenance, override và summary, `:575 memory_is_earlier` và `:580 eligible_memory` lọc theo mốc. `mangat_continuation.py:108 continuation_context` giới hạn chapter trước, `:154–158` đọc xưng hô có hướng, `:267 match_pages` ghép bản tham chiếu. `mangat_memory.py:223 extract` thực hiện trích xuất. Các điểm chính này có cùng vị trí dưới `desktop_qt_ui/` ở runtime `aded1be`. `docs/work/STATUS.md:7–12` ghi Reader, memory và embedding là **Prototype**. Source browser, Novel, EPUB và shared packs còn **Proposed**.
- **R03 · Implementation trong clone.** MangaT Runtime `manga_translator/translators/common.py:1215 draw_text_boxes_on_image`, `:1859` bật scene prompt tiếng Việt. Lilybeta `app/core/ai.py:232 annotated_jpeg`, `app/core/screentone.py:21 restore_screentone`. Đối chiếu với numbered Vision và screentone có sẵn trong MMT trước khi cân nhắc thay thế.
- **R04 · Implementation trong clone.** Lilybeta chủ yếu ghép bản dịch có sẵn với vùng OCR. `app/core/local_translation.py:11 Translator` dùng NLLB cho scoring và `semantic_review.py:87 _signature` kiểm tra phiên bản nguồn, `:189 verify_page` kiểm tra assignment. `app/core/psd_export.py:82 fallback_runs` và `:333 export_without_photoshop` là nguồn đối chiếu font và PSD. Kết quả layer PDF của MMT vẫn cần đối chiếu native riêng.

## Bằng chứng tái sử dụng

- Audit gốc để tra nguyên nhân và số đo Vol 31–34. Bảng phân loại MMT trong audit dùng mốc `501d5cd`. R00 đã xác minh lại các phần ảnh hưởng baseline và giữ các số lịch sử theo đúng phạm vi. Audit gốc (cục bộ).
- Bộ đánh giá chất lượng và mẫu vàng có sẵn. `tools/eval_gold.py:148 score`, `:212 evaluate` có đường đọc dữ liệu cục bộ với `live=False`. Các forecast trong kế hoạch cũ chỉ dùng làm giả thuyết. [Manifest mẫu vàng](../../../tools/eval_pages.json) · [SP0–SP4](../../plans/mmt_speed_optimization_plan.md) · [WP0–WP8](../../plans/mmt_translation_upgrade_plan.md).
- Bằng chứng local sau audit gồm checkpoint Vol 35, báo cáo clean theo vùng, kết quả đo lại PDF và test regression. Tra phạm vi từng phép đo trong [baseline](MMT_BASELINE.md#vol-35--số-đo-đã-có).

## R01 — Performance Engineering

[Phân tích sáu cải tiến, sơ đồ pipeline, kế hoạch benchmark và backlog](R01_PERFORMANCE_RESEARCH.md). Báo cáo bổ sung A/B MAGI CPU–MPS native trên 5 trang M4, phân nhóm thời gian clean của 27 trang đã xuất và ước lượng trần overlap theo 5 cửa sổ dịch. Các ngưỡng nghiệm thu là tiêu chí cho lần thử tiếp theo.

| Nguồn ghim | Điểm tra cứu hiệu năng |
|---|---|
| MMT `3ea1760` | `manga_ai/worker_daemon.py:219 with_scan_ahead`, `translation/autopilot.py:149` gọi callback nhóm cuối, `clean_refinement.py:185 local_inpaint`, `magi_layout.py:98 panels`, `scripts/core.jsxinc:1284 saveAsWithTempFallback`. |
| MangaT Runtime `aded1be` | `manga_translator/utils/concurrent_pipeline.py:47 __init__` và `:160 _enqueue_translation_task`, `manga_translator/inpainting/ballon_fill.py:262 inpaint_regions_per_block`, `test/test_per_block_inpainting.py:406` kiểm tra mặc định theo thiết bị. |
| MangaT `918c65f` | `runtime/desktop_qt_ui/editor/render_coordinator.py:18 invalidate_document`, `runtime/desktop_qt_ui/editor/core/async_job_manager.py:109 cancel_all`. |
| Lilybeta `3f75b9b` | `app/core/inpaint_util.py:8 square_around`, `semantic_review.py:87 _signature`, `psd_export.py:29 clean_layer` và `:313 export`. |

## R02 — Context, Story Memory và RAG

[Sáu cải tiến, schema, provenance, retrieval và benchmark held-out](R02_CONTEXT_MEMORY_RAG.md). Bốn job Vol 31–33 có 1.051 lượt yêu cầu, 1.032 lượt khớp log kết quả và 972 bubble duy nhất có kết quả. Project Vol 31–35 ghi 0 bản dịch `human_approved`. Số liệu cùng phương pháp đếm nằm trong mục đầu của R02.

| Nguồn | Điểm tra cứu |
|---|---|
| MangaT `918c65f`, runtime GPL-3.0 | `runtime/desktop_qt_ui/mangat_memory.py:111 parse_notes` và `:166 save_notes`, `mangat_store.py:575 memory_is_earlier`, `mangat_continuation.py:108 continuation_context`, `:267 match_pages`, `:489 publish_chapter`. |
| MangaT RAG prototype | `runtime/manga_translator/mangat_rag.py:157 _rank_examples`, `:208 style_examples`, `runtime/manga_translator/manga_translator.py:5478`, `runtime/embedding/README.md`. |
| MMT `3ea1760` | `manga_ai/translation/continuity.py:26 dialogue_memory`, `cast.py:111 render_prompt`, `service.py:569 effective_profile`, `:1251 accept`, `manga_ai/alignment_assist.py:30 encode`, `tools/eval_pages.json`. |
| Lilyzono Web | UI công khai có tùy chọn pre-scan nhân vật/xưng hô cả chương và ảnh đánh số. Bằng chứng cùng giới hạn xác minh ghi trong R02 mục 6. |

## R03 — OCR, thị giác máy tính, clean và redraw

[Sáu hướng nghiên cứu, A/B trame, điều kiện nghiệm thu và bộ QA cho Terra](R03_VISION_CLEAN_RESEARCH.md). Đối chiếu 14 mẫu × 2 thuật toán. Lilybeta khôi phục thêm ba mẫu trame tổng hợp, gồm một mẫu dùng FFT. Cả hai từ chối sáu crop Vol 35 và cùng làm mất nét nằm trọn trong lỗ ở mẫu đối chứng. Số đo theo crop (`work/r03-terra/tone-results.json`) · 11 vùng clean cần duyệt (`work/r03-terra/regions.jpg`)

| Nguồn ghim | Điểm tra cứu |
|---|---|
| MMT `3ea1760` | `manga_ai/tone_screentone.py:123 restore_screentone`, `flat_ink.py:8 flat_ink_mask`, `engine_art_draft.py:54 render`, `clean_refinement.py:185 local_inpaint`, `translation/service.py:395 _needs_visual_ocr`, `translation/evidence.py:12 normalize`, `cover_redraw.py:53 redraw_cover`. |
| Lilybeta `3f75b9b` · MIT | `app/core/screentone.py:21 restore_screentone`, `:113 _screen_frequencies`, `:159 _restore_resampled`, `source_ocr.py:156 prepare`, `semantic_review.py:189 verify_page`, `cloud.py:197 align_to`, `app/photoshop.py:271 redraw_sfx`. |
| MangaT Runtime `aded1be` · GPL-3.0 | `manga_translator/inpainting/ballon_fill.py:14 solid_fill_pure_bubbles`, `:159 _group_components_by_region`, `:262 inpaint_regions_per_block`, `detection/panel_finder.py:84 calc_panel_contours`. |

## R04 — Chất lượng sản xuất, phản hồi biên tập và dàn chữ

[Báo cáo R04 và thiết kế phép đo trên 100 bóng](R04_PRODUCTION_QUALITY.md). Bốn job Vol 31–33 có 1.032 lượt sửa khớp log và dòng project. Trong đó 861 lượt còn câu cũ, 2 lượt trùng câu sau sửa và 169 lượt khác cả hai. Cả năm project Vol 31–35 có 0 kết quả dịch hoặc lettering mang trạng thái human_approved. Kiểm tra chữ trích xuất từ 16 cặp PDF bổ sung bằng chứng ở mức trang. [Các crop OCR thiếu lời dùng cho adaptive review](R03_VISUAL_EVIDENCE.md)

| Nguồn | Điểm tra cứu |
|---|---|
| MMT `3ea1760` | `Photoshop_Typeset.jsx:1355 reviewRelayout`, `manga_ai/translation/service.py:1251 accept`, `:1280 approve_lettering`, `alignment_assist.py:44 suggest`, `scripts/core.jsxinc:280 planLayout`, `:511 metricKey`, `:1085 wrapScored`, `translation/continuity.py:129 review`. |
| Lilybeta `3f75b9b` | `app/core/semantic_match.py:118 optimize`, `semantic_review.py:128 confirm_region`, `balloon_layout.py:82 fit_lobe`, `vi_words.py:87 joined`, `typeset.py:468 _break`, `typeset_profiles.py:251 lettering_features`. |
| MangaT `918c65f` và Lilyzono | `runtime/desktop_qt_ui/mangat_continuation.py:267 match_pages`. Lilyzono Photoshop local `native-typeset.jsxinc:128 planLines`, `:202 place`; Web công khai có nhập bản dịch sẵn, Studio so gốc và tùy chọn ảnh đánh số. |

## R05 — Phản biện kiến trúc và bàn giao

[Roadmap chờ duyệt](R05_FINAL_ROADMAP.md) gồm một hotfix (`H0`), chín gói V5 (`P1–P9`), ma trận kế thừa + hình thức tích hợp + license, kiến trúc, bộ đo, phân công model/reasoning và backlog. [Bàn giao triển khai](IMPLEMENTATION_HANDOFF.md) ghi điểm sửa, fixture, contract ghi/khôi phục và tên test cho từng gói. Hai tài liệu dùng cùng mốc R00 `main@3ea1760` và đã kiểm chứng sạch toàn bộ liên kết nội bộ, 24 tệp test và 68 điểm tra cứu source (42 MMT + 26 đối thủ). Chưa có benchmark triển khai V5.

| Kết quả đối chiếu R05 | Bằng chứng và cách dùng |
|---|---|
| Rà soát nhanh có thể duyệt cả nghĩa khi editor chỉ sửa style/ngắt dòng | **H0: ĐÃ COMMIT LOCAL `a018489` (PASS WITH CONDITIONS).** Sửa [reviewRelayout](../../../Photoshop_Typeset.jsx#L1355) và [openTranslationReview](../../../Photoshop_Typeset.jsx#L1476); diff tại [H0_Photoshop_Typeset.patch](../../implementation/H0_Photoshop_Typeset.patch). |
| Phân rã hiệu năng M4, MAGI reload và lỗi save 014 | **P1: ĐÃ COMMIT LOCAL `050c685` (PASS).** Opt-in [perf_trace.py](../../../manga_ai/perf_trace.py) + `MTA.perf` ([core.jsxinc](../../../scripts/core.jsxinc#L165)). Overhead −0,70% Photoshop *(trong dao động đo)* / +0,68% MAGI; pixel composite `max_abs_diff=0`; `text_layer_creation` (`8,9258 s` p50) gấp ~8,3× `pdf_save_first` (`1,0713 s`, mở nhánh benchmark `P4-B`); MAGI reload sau eviction `0,63–0,67 s`; 014 chưa tái hiện lỗi đĩa. Xem [P1_PERFORMANCE_REPORT.md](../../implementation/P1_PERFORMANCE_REPORT.md). |
| Đối soát 1.051 lượt sửa tay Vol 31–33 và tích hợp UI | **P2-A: ĐÃ COMMIT LOCAL `c565336` (PASS)** ([feedback_importer.py](../../../manga_ai/feedback_importer.py), [cli.py](../../../manga_ai/cli.py#L63)). **P2-B: ĐÃ COMMIT LOCAL `4f462b4` (PASS, `1107-ui.7`)** ([openFeedbackImporter](../../../Photoshop_Typeset.jsx#L1562), 7/7 smoke native Photoshop 26.11.7 PASS). **P2 Pilot** chờ nghiệm thu thời gian biên tập thật tại `work/p2_pilot_25_sandbox/pilot_batch_25.json`. Xem [P2_IMPLEMENTATION_REPORT.md](../../implementation/P2_IMPLEMENTATION_REPORT.md). |
| Scan-ahead từ Photoshop snapshot trên ảnh grayscale mode L | **P7: ĐÃ COMMIT LOCAL `fcb4570` (PASS WITH CONDITIONS — opt-in mặc định TẮT).** Contract `source_snapshot` tách khỏi `source_jpeg` ([volume_scan.py](../../../manga_ai/volume_scan.py)), bounded queue `max_items=1`/`128 MiB` + pressure guard ([worker_daemon.py](../../../manga_ai/worker_daemon.py#L229)), `buildScanAheadPlan` ([Photoshop_Typeset.jsx](../../../Photoshop_Typeset.jsx#L945)). 34/34 JS + 582/582 Python PASS; A/B lát cắt ranh giới Vol 35 (`n=3` cặp warm, Photoshop 26.11.7): wall **−8,97%** tại ranh giới *(không diễn giải toàn pipeline)*, export p95 **+0,31%** *(sơ bộ, n=3)*, swap **0 MB**, parity **7/7** (`max_abs_diff=0`). Rollback: `git revert fcb45707276ee3696498708d4469308ef3a1580f`. Xem [P7_BENCHMARK_REPORT.md](../../implementation/P7_BENCHMARK_REPORT.md). |
| 005 B006, 021 B005, 027 B004 và nổ Vision OCR sau SP1 | **P3: ĐÃ COMMIT LOCAL `ef5e963` (PASS WITH CONDITIONS).** [evidence.py](../../../manga_ai/translation/evidence.py), [grouping.py](../../../manga_ai/translation/grouping.py), [service.py](../../../manga_ai/translation/service.py#L395), [cli.py](../../../manga_ai/cli.py#L254), [test_p3_ocr_audit.py](../../../tests/test_p3_ocr_audit.py). 589/589 Python + 34/34 JS PASS; audit 145 segment Vol 35 sau SP1: Vision eligible **97,93% → 21,38%**, request ước tính **21 → 7** *(không diễn giải thành chi phí API thật)*, sentinel prompt **142 → 0**, bảo toàn **6/6 lỗi đã biết** *(không diễn giải thành recall tổng thể 100%)*, 3 FN & 11 FP. Rollback: `git revert ef5e963a7b278b44a138c4b301e8539db39325b3`. Xem [P3_IMPLEMENTATION_REPORT.md](../../implementation/P3_IMPLEMENTATION_REPORT.md). |
| Visual QA typesetting | **P4-A: PASS WITH CONDITIONS (commit local `52ff22c`, chưa push).** [layout_plan.py](../../../manga_ai/layout_plan.py), [core.jsxinc](../../../scripts/core.jsxinc#L1210), [test_p4a_vi_typesetting.py](../../../tests/test_p4a_vi_typesetting.py). 598/598 Python + 34/34 JS PASS; parity 118/118; tổng native placement **229/230** (`118/118` dev + `111/112` held-out; 1 ca chung min-size `v31_052 B006`), 0 regression mới, 0 lỗi `paragraphText`, 7/7 PDF mở lại 100% `LayerKind.TEXT`. Dev: cờ lõi **−52,08%**, `width CV p50` +10,62%, typeset −1,06%; Held-out sau chốt: cờ lõi **−45,61%** (không tuyên bố ≥50%), `width CV p50` +16,91%, 0 bóng giảm >5%, typeset +2,45%. Xem [P4A_IMPLEMENTATION_REPORT.md](../../implementation/P4A_IMPLEMENTATION_REPORT.md) và [R04 Visual Evidence](R04_VISUAL_EVIDENCE.md). |
| Benchmark chất lượng Translation V4 | **ĐÃ LẬP TEST PLAN (0 API call, chờ P2 Pilot + duyệt Pha 1B).** [TRANSLATION_V4_BENCHMARK_TEST_PLAN.md](../../plans/TRANSLATION_V4_BENCHMARK_TEST_PLAN.md). Khảo sát read-only 2.869 bóng / 275 nhóm Vol 31–33 & 35 (`draft_translation` vs `semantic_translation` Integrated Review V4 vs `human_approved`), thiết kế 7 trục đánh giá, chống rò rỉ held-out `tools/eval_pages.json` và cổng quyết định cho P6 / Story Memory / RAG / Selective Review. |

## Translation V4 · chấm mù development

- [Báo cáo Phase 1B và telemetry](../../implementation/TRANSLATION_V4_BENCHMARK_REPORT.md) · [Công cụ, rubric và schema](../../../tools/phase1b/README.md)
- [Character Profile, cast_prompt và provenance theo trang](../../implementation/TRANSLATION_V4_CAST_AUDIT.md)

## Release hardening · 10/12/2026

- RH1 được nghiệm thu PASS WITH CONDITIONS và đã commit local tại `899a184`. [Báo cáo RH1](../../implementation/RH1_IMPLEMENTATION_REPORT.md) · [Handoff và rollback](IMPLEMENTATION_HANDOFF.md)
- Balloon ONNX, checkpoint gốc, lịch sử giấy phép, điều kiện theo cách dùng và các ứng viên thay thế. [License Resolution Audit](../../implementation/LICENSE_RESOLUTION_REPORT.md)
- Cài mới và tái lập wheel từ PyPI, first run, cache và CPU fallback trên macOS Apple Silicon. [RH2 Fresh Install Test Plan và kết quả](../../plans/RH2_FRESH_INSTALL_TEST_PLAN.md)


## Overnight V5/V6 · Đối chiếu kế thừa

Các clone ghim vẫn dùng `918c65f` MangaT, `aded1be` MangaT Runtime và `3f75b9b` Lilybeta. Lần kiểm này đối chiếu memory/cutoff, match_pages, block-inpaint, screentone FFT và fit_lobe. Web xác minh giao diện pre-scan/model local của Lilyzono, model card chính thức Hy-MT3, Index-Translate và lịch sử JVR v3. SHA HEAD upstream của ba repo vẫn chưa xác minh lại được qua GitHub API. [Ma trận nguồn, quyền và quyết định](../../implementation/MMT_TECHNOLOGY_INHERITANCE_MATRIX.md)

Bằng chứng mới về SQLite P6, truy xuất exact/FTS/E5, P8 candidate và P9 block benchmark nằm trong báo cáo overnight. Loại bằng chứng là fixture tổng hợp (E5 và LaMa dùng weights checksum trong cache). Chất lượng dịch editor, reference edition thật, visual/native và phạm vi volume giữ điều kiện nghiệm thu của R05.

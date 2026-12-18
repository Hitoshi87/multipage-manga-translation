# MMT · Tiến độ và các việc tiếp theo

[Lịch sử thay đổi](CHANGELOG.md) · [Tổng hợp kết quả và việc còn mở](docs/research/README.md) · [Cách bật từng tính năng](docs/runtime/upgrade-status.md)

Các mục dưới đây giữ trạng thái tại thời điểm đo, mới nhất ở trên. Tệp trong `work/` chỉ có trên máy chạy thử.

## MMT V7 · Kiểm toán, vá lỗi P1/P2 & kiểm chứng thực tế Vol 35 · 18/12/2026

Đã gộp nhánh `fix/v7-audit-review` (từ mốc `2dfaa3b`) vào `main` cục bộ. Gồm 5 phát hiện kiểm toán V7 (khóa nút xuất khi mở project B lỗi, `autopilot` tách `queue_done`/`all_completed` và mã thoát CLI `0/3/4`, `--estimate-only --preset` chỉ đọc trong bộ nhớ, đồng bộ mặc định preset `balanced` = `1107`/`jpn_vert`/`psm=5` kèm log cấu hình thực tế, chẩn đoán môi trường desktop), 6 lỗi P1 (`start_photoshop(app)`, resolve lại `pid` kèm giới hạn crash, tách `attempt_cancel` theo trang khỏi `cancel` người dùng, 4 chốt an toàn cho `allow_unverified_context`, nhật ký + lọc OCR nghi ngờ ở `verify_sources`, kiểm `evidence_version`/`proof_sha256`/`proof_accel` và `protected` ở `model_supported_text`), 4 nâng cấp thực chiến (quét trực tiếp JPEG/PNG xám `mode='L'`, xả `koharu_worker` sau chặng quét với idle timeout 45 giây, nối `series_root` + `Chế độ nháp` lên hộp thoại `Series Memory`, nâng mặc định tab **Tự động** lên `HighRes 1920` / `target_crop` / `1107 → art_draft → baseline` và bỏ model cũ cứng), và cụm P2 cốt lõi (SQLite v4 backup `.v<N>.bak` + `read_only=True` + bảo vệ nâng cấp khi FTS5 lỗi, kiểm scope mọi trạng thái `decide_batch`, `memory_fallback_count` + `--fail-on-memory-unavailable`, park ngay lỗi `finish_reason=length`/permanent, `configure_tessdata` dùng `all(...)`, chặn `art_draft` khi thiếu `animeheadsv3.onnx` + sửa `flat_masks`, giữ text mồ côi khi cắt crop OCR `foreign_mask(..., ocr=True)`).

Kiểm chứng thực tế 100% offline trên bản sao tạm *The Chef* Vol 35 (0 đ API, không sửa ảnh gốc): `183/183` trang đi `direct_jpeg` (trước `1/183`); quét + OCR Baberu 8 trang (`006, 008, 011, 014, 022, 028, 029, 040`, 2 lô × 4 trang) hết `98,21` giây (~`12,3` giây/trang), `koharu_worker` tự thoát sạch sau cả 2 lô; `014.jpg` giữ `11/11` bóng thật và bỏ bóng ma `B009` trên mặt; `1107` xóa sạch `53/53` bóng không bị guard về `0` pixel mực tối trong vùng `safe` (chỉ giữ `011 B001` `1107_HIGHRES_PROTECTED`), so với `art_draft` (`48` applied, `4` skipped, `2` review) và `baseline` (`44` applied, `8` skipped, `2` review); `verify_sources` trên 30 trang duyệt `127` và bỏ qua `15/15` ca bất đồng `visual_ocr` thật. Từ lượt test này đã vá thêm 3 lỗi thực tế (`4ca5dfd`): (1) giữ **hiện** layer chữ Việt gắn nhãn `[CẦN DUYỆT CLEAN]` (và ghi `export_review.clean_review`) cho `review_ids` đã vẽ pixel (`1107` / cắt mép mờ, kèm `painted_ids` khi `layer_split='single'`) trong khi vẫn ẩn vùng guard, vùng rỗng pixel và `ink_clipped_ids`; (2) hạ `repeating_jp_terms` xuống `min_count=1` và cho qua `ocr_suspect` khi `valid_visual_ocr` đồng thuận chính xác cụm NFKC (bắt đúng `希望の里` ở `022.jpg`); (3) đồng bộ `auto_clean` của `hybrid_closed_balloon` khi `geometry_evidence ≠ 'closed_white_component'` hoặc dưới 3 ký tự CJK.

Xuất lại bằng **Adobe Photoshop 2025** thật sau khi vá (PDF + PSD giữ layer, `mode=type_layers`, 0 tài liệu mở sót): `008.jpg` (`1107`, `allow_hidden_draft=false`, `16,8` giây) đạt `verified`, `hidden=[]`, `3/3` hiện trong `clean_review`; `014.jpg` (manifest cũ 12 bóng, `allow_hidden_draft=true`, `30,5` giây) đạt `verified`, `11/12` bóng đã vẽ hiện rõ, chỉ ẩn duy nhất bóng ma `B009` rỗng pixel. Kiểm thử cục bộ: **895/895** test Python, **39/39** script JS, `apps/mmt-desktop` (`npm run build` + `cargo test`: `3 passed, 0 failed`), source bundle `394` tệp. Chi phí API mới: 0 đ. Chưa có benchmark trọn gói toàn tập từ ảnh gốc tới bản biên tập cuối.

Việc còn mở: Desktop P2 (`#7–#15`), `#22` (`--max-cost`), `#24` (cache `O(groups×vols)`), `#27–#29`, nhóm giấy phép & đóng gói (`balloon.onnx`, Tauri ACL, Windows), 21 mục P3 nhỏ, và `U5` (`MMT_APP_DATA_DIR` / xuất bản phẳng gọn). Xem chi tiết tại [CHANGELOG.md](CHANGELOG.md) và [hướng dẫn V7](docs/runtime/optimal_workflow_guide.md).

## Đợt 6.4.1 · Visual QA có ngữ cảnh và rà theo vùng · 13/12/2026

Phát lại 42 phản hồi trên 67 vùng Vol 26. 4/8 đề xuất bị chặn chép nhanh, còn 17 vùng cần rà. Rà tập trung chọn 18 vùng trên 9 trang. Cùng phiếu Carbon, tổng lỗi 2 → 3 và 1 → 2 so với chấp nhận toàn bộ đề xuất 6.4. Đối chiếu tranh xác nhận bộ lọc chặn ba đề xuất sai. Kiểm thêm vai, Series Memory và Exact trên bản sao riêng qua transport giả lập. Chi phí mới 0 đ. Giữ Beta.

## Đợt 6.4 · Visual QA Beta · 13/12/2026

Kiểm nghĩa sau dịch theo ảnh đánh số của một trang. Trên 67 vùng Vol 26 trang 100–111, Carbon đề xuất 8 câu và yêu cầu xem lại 2 vùng OCR. Chấm mù hai chiều với cùng model, mô phỏng chấp nhận cả 8 đề xuất. Số vùng có lỗi dịch lần lượt 2 → 2 và 2 → 1 khi tách OCR. Lỗi nghĩa 2 → 1 mỗi lượt. Chưa có bằng chứng giảm ổn định hoặc cải thiện hành động, chủ thể và người nghe. Phí theo giá API 4.200 đ, riêng Visual QA 1.200 đ.

Sau khi chấm, bổ sung cảnh báo tại máy cho thay tên, đổi số người và người nghe chưa xác nhận. Chưa nghiệm thu độc lập. Giữ mặc định tắt và cần editor duyệt. [Hướng dẫn](docs/runtime/upgrade-status.md) · Báo cáo cục bộ `work/phase64/BAO-CAO.md`.

## Đợt 6.3.1 · Đối chiếu vai tại máy · 13/12/2026

Phát lại 28 phản hồi Carbon, giữ cả 5 trang bỏ qua trong bộ 180 vùng Vol 31–33. Không tốn thêm phí API. So với 6.3, sai 57 → 10 và cần xử lý 98 → 69 trên 21 trang. Đúng người nói 101 → 107 trên 152, người nghe 72 → 89 trên 130, cặp 55 → 84 trên 128. Trong 47 vùng giảm sai, 21 đã khớp, 26 còn thiếu hoặc chưa rõ. Thêm 8 vùng thiếu đã khớp. Không có vùng vốn đạt chuyển thành lỗi.

Đạt hai ngưỡng trên bộ đã dùng để chỉnh, giữ Beta. Cần đo độc lập trước khi bật mặc định. Báo cáo cục bộ ở `work/phase631/BAO-CAO.md`. [Kiến trúc trước khi tách app và đề xuất 6.4](docs/architecture/MMT_V6_PRE_DESKTOP.md)

## Đợt 6.1–6.3 · Smart Vision Beta · 13/12/2026

Bổ sung gợi ý người nói và người nghe từ ảnh đánh số, trang trước và mẫu nhân vật. Dùng cùng 180 vùng Vol 31–33, giữ mốc gán mẫu của đợt 3. Vai nói đúng 54 → 101 trên 152, vai nghe 15 → 72 trên 130, cặp đúng 15 → 55 trên 128. Còn 98/180 vùng cần xử lý, gồm 57 sai, 23 thiếu và 18 chưa rõ. So với 6 vùng sai ở MAGI, nguy cơ phải sửa gợi ý tăng. Giữ kiểm duyệt thủ công. Ưu tiên chặn nhầm người mới, người ngoài khung và đo thời gian sửa trên tập độc lập.

28 lượt Carbon cho 132 mục tiêu, ước tính 2.800 đ theo giá tuyến. Kiểm tra bằng chứng SQLite dùng dữ liệu mô phỏng. Báo cáo cục bộ ở `work/phase6/BAO-CAO.md`. [Cách dùng](docs/runtime/upgrade-status.md)

## Đợt 1.5 · QA v7.4 Beta · 13/12/2026

Thêm mốc chuyển người nghe trong một bóng, kiểm tra tên công ty, tiếng lóng và đối chiếu phiếu chấm đảo nhãn. Mặc định tắt. Đã lưu 7 đề xuất trên bản sao 43 bóng Vol 30. Hai tên công ty chờ xác minh. Nhóm 035 có bản nháp qwen3.8-flash dù yêu cầu Carbon.

Vol 29 trang 011–024, 85 bóng, toàn bộ lượt dịch và chấm là Carbon. Đợt 1 → v7.4 có 4 → 4 và 2 → 2 bóng bị gắn lỗi. Chưa đạt 20%. Dữ kiện từ cả Memory và Exact đến 62 → 78 bóng. Cần kiểm tra riêng trường hợp đổi người nghe, tên công ty, thiếu dữ kiện và các lỗi hai nhánh cùng mắc. Báo cáo cục bộ (`work/phase15j/BAO-CAO.md`)

## Đợt 1.5 · QA v7.3 Beta · 13/12/2026

Đã thêm nhãn độc thoại, lời kể và vai được nhắc tới theo bóng, đính kèm vai đã duyệt, lọc cảnh cũ trước Exact và E5. Mặc định tắt. Hai lỗi xưng hô ở Vol 41 trang 031 và 036 đã hết trên bản sao có bổ sung vai và cảnh. 036/B003 chờ xác minh nghĩa.

Vol 30 trang 029–040, 84 bóng, Carbon chấm mù đợt 1 → v7.3 lần lượt 3 → 3 và 1 → 2 bóng lỗi. Chưa đạt 20%. Sau khi khóa điểm, sửa cách tính giới hạn dữ kiện theo ID ngắn cho lượt v7.3 mới. Phát lại ngoại tuyến giảm từ 52 xuống 0 cảnh báo thiếu Memory, chưa đo lại chất lượng dịch qua API với thay đổi cuối. Cần xử lý đổi người nghe trong một bóng và xác minh cách đọc tên công ty. Báo cáo cục bộ (`work/phase15i/BAO-CAO.md`)

## Quay lại đợt 1.5 · QA v7.2 Beta · 13/12/2026

Giữ đợt 5 ở Beta. QA v7.2 tùy chọn sửa sau Review văn bản trên nguồn đã xác nhận, lưu bản gốc và đánh dấu chờ duyệt. Các lượt v7.1 giữ nguyên. Đã phát lại 444 bóng trên bản sao Vol 34, 36–41 với cùng phản hồi đã lưu. Trên mẫu hồi quy sau chỉnh, 20 đề xuất xử lý đúng lỗi cũ theo đối chiếu nội bộ. Lỗi nghĩa 33 → 16, tên 4 → 3, xưng hô và sắc thái 10 → 8. Không tự duyệt.

Ở thời điểm chưa dùng từng mẫu để chỉnh v7.2, Vol 39–40 vẫn 7/103 bóng bị đánh dấu, Vol 36 vẫn 9/66. Chưa đạt giảm ổn định 20% trên dữ liệu giữ riêng. Tiếp theo cần tập chưa xem và người chấm độc lập. Báo cáo cục bộ (`work/phase15g/BAO-CAO.md`)

## Đợt 5 · Story RAG và tên nhân vật · 13/12/2026

Đợt 4 giữ Beta. Đợt 5 đã có bản ngoại tuyến, Story RAG vẫn mặc định tắt. Trên bản sao The Chef Vol 31–33, giữ Series Memory ở cả ba lượt, Exact và E5 gửi đủ 8/8 dữ kiện dự kiến so với 4/8 khi tắt Story RAG. Phần tăng thêm là 4 tóm tắt. Cả ba lượt đều gửi đúng 3/3 tên và 1/1 quy tắc xưng hô. Mẫu chỉ có 5 bóng cần dữ kiện trong 171 bóng. Chưa có phép đo bản dịch mới.

QA riêng cho The Chef sửa 50/52 bóng nhầm Shinjuku trên 1.486 bóng đã lưu, giữ hai bóng Vol 32 để rà ở 155/B007 và 170/B005. Khi thử 28 trích đoạn với 21 bóng, E5 có cả kết quả thừa. Ưu tiên thử Exact trước khi bật E5. Báo cáo ngoại tuyến cục bộ (`work/phase5/BAO-CAO.md`)

## Đợt 4 · Tóm tắt và học sửa tay · 13/12/2026

Đã có bản Beta ngoại tuyến. Chọn chủ đề tự động, trích lời có dẫn nguồn, đề xuất tên và xưng hô từ quyết định duyệt nghĩa. Cần editor duyệt riêng trước khi sử dụng. Đợt 3 vẫn ở Beta.

Đối chứng 180 vùng trên bản sao Vol 31–33 với 9 câu nguồn được duyệt mô phỏng. Trên 171 vùng còn lại, tìm đủ 8 lượt dữ kiện dự kiến ở 5 bóng. Cả 4 bóng đối chứng trong kiểm tra Draft và Review đều không nhận nhầm. Gợi ý đúng người nghe tăng từ 13 lên 14, số cặp đúng giữ nguyên 13, số vùng cần xem giữ nguyên 132. Tính trên cả 180 vùng như đợt 3 vẫn còn 139 vùng cần xem. Mẫu phát triển này chưa đánh giá bản dịch mới. Báo cáo ở `work/phase4/BAO-CAO.md`.

Ưu tiên kiểm tra xung đột glossary Ajisawa và Shinjuku trong profile cũ, bổ sung chứng cứ vai ngoài khung và kiểm tra độc lập khi xếp hạng Story RAG ở đợt 5.

## Đợt 3 · Vai từ ảnh · 13/12/2026

Đã thêm pre-scan MAGI ngoại tuyến theo yêu cầu ở Series Memory, xem ảnh đánh số, gán ID mẫu và sửa từng vai. Giữ Beta. Không tự duyệt vai. Mẫu ảnh chỉ có hiệu lực trong project và phạm vi đã gán.

Trên 180 vùng Vol 31–33, 32 mẫu hình được gán thủ công sau khi chấm trang tương ứng. Trong các trường hợp có nhãn đối chiếu, đúng 54/58 gợi ý người nói trên 152 vai cần xác định, 15/17 gợi ý người nghe trên 130 vai và 15/16 cặp trên 128 cặp. Còn 139 vùng cần xem, gồm 6 gợi ý sai, 114 thiếu vai và 19 chưa rõ. Không tự xác nhận OCR. Đây là mẫu phát triển, chưa có chấm độc lập. Báo cáo ảnh và các ca cần xử lý ở `work/phase3/index.html`.

Ưu tiên bổ sung ngữ cảnh người nghe khi chuyển khung, kiểm tra người ngoài khung và mẫu nhân vật giống nhau. Đợt 4 cần tách gợi ý khỏi vai đã xác nhận khi tổng hợp chương.

## Đợt 2 · Ngữ cảnh theo cảnh · 13/12/2026

Đã mở đợt 2. Giữ QA v7.1 ở Beta, mặc định tắt. Mốc giảm ổn định 20% lỗi dịch vẫn áp dụng khi cân nhắc đổi mặc định. Theo dõi tiếp 31 vị trí cần xem trên 16 trang Vol 31–33. Riêng trong 10 bóng đã sửa, cách đọc 久輪遠 ở Vol 32 trang 070/B001 còn chờ xác nhận. Xem bản sao tại `work/phase15f/index.html`.

Đã thêm bộ lọc ngữ cảnh theo cảnh tùy chọn, độc lập với QA v7.1. Trên 180 bóng Vol 31–33, giữ đủ 26 liên kết đã đánh dấu ở Draft và Review. Giảm 21,48% ký tự đầu vào với giới hạn 64.000 và 17,57% với giới hạn 32.000. Mỗi cấu hình có 66 yêu cầu giả lập. Phát lại 130 bóng Vol 34 và 41 với Memory và Story RAG Exact giữ nguyên dữ kiện và 8 cảnh báo nghĩa. Chưa đo chất lượng dịch mới hay giá API. Báo cáo cục bộ ở `work/phase2/BAO-CAO.md`.

Tiếp theo là gợi ý vai từ hình ảnh ở đợt 3, tóm tắt chương và phản hồi ở đợt 4, xếp hạng Story RAG ở đợt 5. Khi thử lại đợt 1, tách lỗi OCR, vai, truy xuất và dịch theo từng bóng.

## Đợt 1.5 · QA v7.1 ngoại tuyến · 13/12/2026

Lượt mới bật bắt buộc Memory và Story RAG dùng schema 8. Thêm đối chiếu furigana đã xác nhận tại từng bóng, biệt danh, xưng hô, thuật ngữ và chủ thể hành động. Không tự sửa bản dịch hay duyệt dữ kiện.

Trên 130 bóng Vol 34 và 41, phát lại bản v7 cũ với cùng nguồn cho thấy cảnh báo khớp 4 → 8 trong 10 bóng từng bị ít nhất một lượt đánh dấu. Thêm furigana đã đối chiếu trên bản sao thì khớp 9. Đây là hồi quy trên lỗi đã biết. 180 bóng Vol 31–33 có nguồn chưa duyệt cho kết quả bằng nhau ở cả ba phiên bản khi thử với tên chuẩn Ajisawa. Chưa có điểm chấm mù mới, chưa xác nhận mức giảm ổn định 20%. Xem báo cáo cục bộ ở `work/phase15e/BAO-CAO.md`. Tách các trang đã xem ra khỏi bộ chấm độc lập tiếp theo.

## Đợt 1.5 · Hoàn tất Vol 40 và đối chứng QA v7 · 13/12/2026

Chưa sang đợt 2. Vol 40 đã đủ 43/43 bóng với QA v6 sau khi thay ID dài bằng ID ngắn riêng cho trang 013. Hai lượt Carbon ghi 3 → 2 và 2 → 2. Không cộng Vol 40 vào kết quả v7.

| Mẫu độc lập | Số bóng | Đợt 1 → v7 lượt A | Đợt 1 → v7 đảo nhãn | Cả Memory và RAG |
|---|---:|---:|---:|---:|
| Vol 41 | 56 | 2 → 3 | 3 → 2 | 52 |
| Vol 34 | 74 | 5 → 5 | 4 → 5 | 61 |
| Tổng | 130 | 7 → 8 | 7 → 7 | 113 |

Đã phát lại khớp 44 yêu cầu HTTP của v7 trước khi chỉnh tiếp. Sau khi chấm, bổ sung cảnh báo và giữ ID ngắn cả khi Review gần giới hạn. Cần dùng mẫu mới để kiểm chứng tiếp. Không tái sử dụng Vol 41 trang 006–022 hay Vol 34 trang 005–021 làm bộ độc lập. Báo cáo và nhãn ở `work/phase15d/KET-QUA-V7.md` và `work/phase15d/qa-v7.html`. Giữ mặc định hiện tại.

## Đợt 1.5 · Kiểm lại Vol 37–40 · 13/12/2026

Giữ Beta, chưa sang đợt 2. Bản sao Vol 37 và 38 có 12 và 10 câu do trợ lý biên tập, chờ duyệt. Chưa xác định cách đọc 久輪遠. Các kiểm tra v5 và v6 cùng phát hiện 16/22 câu trước sửa. Không xem đây là lỗi tự sửa.

Đợt 1 và QA v6 dùng chung vai, lời Nhật và dữ kiện Exact. Vol 39 có 60 bóng, hai phiếu Carbon đảo nhãn lần lượt ghi 6 → 2 và 4 → 4. Chưa giảm ổn định 20%. Vol 40 có 43 bóng, đợt 1 đủ 43, v6 đủ 29. Trang 013 bị lặp ID, 021 và 022 gặp HTTP 402. Chưa chấm Vol 40. Đã phát lại khớp 40 yêu cầu v6 trên 20 trang có đủ hai bước. Dữ liệu cục bộ ở `work/phase15d`.

QA v7 chỉ thử ngoại tuyến sau khi khóa v6. Ba cảnh báo mới phát hiện từ tiếng Anh lẫn trong câu, sai tên gọi và đảo vai thầy trò ở Vol 39. Cần hoàn tất v6 với bản đã khóa và kiểm v7 trên cảnh độc lập. Không dùng lại Vol 39 trang 005–022 hoặc Vol 40 trang 005–022 làm mẫu mới.

## Đợt 1.5 · Cập nhật 13/12/2026

Giữ Beta và chưa chuyển đợt 2. Đã rà lại sáu câu Vol 36 bằng Carbon Review và lưu kết quả vào bản sao chờ duyệt. Đối chứng đợt 1 cùng vai, dữ kiện và Story RAG Exact, chấm mù đổi vị trí từng bóng hai lượt.

| Phiên bản | Bộ mới | Carbon 1 | Carbon 2 | Có cả Memory và RAG |
|---|---|---|---|---|
| QA v4 | Vol 37 · 73 bóng | 5 → 3 | 2 → 3 | 58 |
| QA v5 | Vol 38 · 72 bóng | 4 → 3 | 3 → 3 | 59 |

Đã kiểm 50 mã băm HTTP của hai bản mới. Không cộng hai tập để kết luận cho v5 vì sau Vol 37 có sửa kiểm tra khẩu ngữ và người thực hiện. Chi phí ước tính 15.800 đ gồm rà Vol 36, dịch và chấm. Dữ liệu cục bộ ở `work/phase15b` và `work/phase15c`. Tiếp tục kiểm quan hệ gia đình, tên tác phẩm và tên thiếu cách đọc. Không dùng lại các trang này làm mẫu mới.

## Dịch và ngữ cảnh · 12/12/2026

[Kế hoạch nâng cấp theo đợt](docs/plans/MMT_TRANSLATION_CONTEXT_ROADMAP.md) bắt đầu với kiểm chứng vai đã duyệt, xưng hô có hướng và QA nghĩa trong Draft và Review. Các bước sau gồm ngữ cảnh theo cảnh, nhận diện vai từ ảnh, tóm tắt chương, phản hồi editor và đối chứng Story RAG trên dữ liệu độc lập.

### Đợt 1.5 · Thử với dữ kiện thật trên bản sao Vol 36 · 12/12/2026

Giữ QA v3 ở chế độ thử riêng. Chưa chuyển đợt 2. Đo trên 66 bóng của 12 trang mới, cùng câu Nhật chép từ ảnh và cùng prompt hệ thống. Vai được xác nhận thủ công trong bản sao. Dùng tên từ Vol 27 và dữ kiện từ ba trang trước ở Vol 36. Mỗi bản bật có cùng dữ kiện. Bản 1.5 ghi được 24/24 biên nhận HTTP cho Draft và Review, 52/66 bóng có cả Memory và Story RAG Exact, phát lại khớp 24 mã băm. Không thay đổi dữ liệu truyện thật.

Hai lượt Carbon chấm ẩn nhãn cho kết quả tắt ngữ cảnh bổ sung 13 và 14 bóng lỗi, đợt 1 có dữ kiện 4 và 5, đợt 1.5 có dữ kiện 4 và 5. Mức giảm riêng so với đợt 1 là 0%. Đọc ảnh bổ sung của trợ lý cho 9 → 6, chưa có editor độc lập. Toàn bộ 99 yêu cầu gồm 3 phản hồi sai ID và 24 yêu cầu chấm, ước tính 9.900 đ theo đơn giá lúc thử. Bộ đo cục bộ nằm ở `work/phase15`. Không tái sử dụng làm tập độc lập sau khi sửa theo lỗi đã thấy.

Ưu tiên kiểm chức danh nhắc đến ở ngôi ba, tránh đoán giới tính người nghe, rà nghĩa cụm từ theo văn cảnh và kiểm tham chiếu qua nhiều câu. Đo lại trên cảnh mới trước khi đổi mặc định.

### Đợt 1 chưa qua kiểm chứng độc lập · 12/12/2026

Đã chạy đủ 116 bóng trên 15 trang Vol 31–33. Carbon chấm ẩn nhãn hai lượt đảo vị trí, lần lượt 5 → 5 và 4 → 5 bóng cần sửa. Mỗi bản có 3 bóng bị gắn lỗi trên 112 bóng nhất quán. Có 114 câu trùng nhau, hai ô khác nhau thuộc một vùng thoại bị nhận hai lần. Chưa đạt mức giảm 20%. Giữ Beta và chưa chuyển đợt 2.

Chế độ bảo vệ bộ kiểm chặn dữ kiện, vai và tên từ Memory. Không có kiểm nghĩa theo mẫu nào kích hoạt. Bảy yêu cầu Review thay đổi chỉ do bỏ mã băm xác minh OCR. Chưa thể kết luận về Story RAG hoặc vai đã duyệt. Mỗi bản tương đương 42 lượt gọi thành công, 4.200 đ theo gói. Ước tính toàn phép thử 8.000 đ sau khi dùng chung yêu cầu trùng, gồm cả chấm và phản hồi không hợp lệ. Không dùng 116 bóng này để chỉnh thuật toán hay làm mẫu độc lập mới.

### Lịch sử thử trên 12 bóng Vol 35

Đã khóa bản sao Vol 35 và thử `series_memory.context_qa` với Story RAG Exact. Khi phát lại 12 bóng, mỗi bước Draft và Review có 19/19 ID vai đã gán, trước đó 0/19. Hai ca ép giới hạn giữ được 2/2 yêu cầu kiểm nghĩa thay vì 0/2. Đây là phép đo nội dung gửi đi. Xem [cách bật và giới hạn](docs/runtime/upgrade-status.md).

Đã hoàn tất cả 12 cặp Carbon trên Vilao, bao gồm 10 cặp chạy tiếp sau HTTP 402. Review v2 giữ nguyên nháp và bổ sung kiểm nghĩa theo kiểu câu. Hai lượt Carbon chấm ẩn nhãn đảo thứ tự cho kết quả 3 → 2 và 5 → 0 bóng cần sửa. Đối chiếu lại tiếng Nhật và cặp thoại cho kết quả 4 → 0 bóng sai nghĩa, tên hoặc xưng hô rõ ràng. Câu 008/B003 còn dài. Các cờ cần duyệt giảm từ 5 xuống 3. Tổng token một lượt giảm từ 144.459 xuống 142.597. Đây là bộ đã dùng để sửa.

## Rà soát trước khi tách app · 12/12/2026

Mốc phát triển sau `74c91bb`. Xem [kế hoạch sửa và các phép đo](docs/plans/MMT_PRE_DESKTOP_AUDIT.md) và [hướng dẫn đọc biên nhận](docs/runtime/upgrade-status.md). Các số đo ở phần lịch sử bên dưới thuộc từng lần kiểm thử riêng.

- **Bộ xuất** đã kiểm trùng tên, thử hard link trước khi chạy chương, lấy mapping cùng revision, xác minh riêng từng định dạng và giữ cảnh báo biên tập khi mất checkpoint. Trên 12 trang Vol 27, cả hai lượt Photoshop mở lại đủ 12 PSD và 12 Photoshop PDF với 66 lớp chữ mỗi định dạng. Chín trang có cảnh báo cần xem về cỡ chữ, viền hoặc vùng phục hồi nền.
- **Khôi phục** đã kiểm năm vị trí gián đoạn khi công bố cặp file trang 008, lặp lại hai lần và phát hiện một trường hợp thay file thủ công. Cần thử thêm ngắt tiến trình giữa lúc ghi file trên bộ giám sát thực tế, kiểm cả scratch disk và lỗi ổ đích.
- **Series Memory và dịch** đã có tự nối dữ kiện giữa tập trong cùng bộ, ấn bản, timeline và kho dữ liệu khi đăng ký. Đã bổ sung kiểm nghĩa với trường hợp đón về và trông nom tạm, hiển thị dữ kiện của từng lần gửi API. Thử nghiệm tắt RAG, Exact và E5 trên 10 bóng mới chưa cho thấy chênh lệch ở điểm nghĩa, tên và xưng hô.
- **Kiểm thử trên máy phát triển** đạt 717 test Python và 37 script JS. ZIP 352 file giải nén đạt 710 test Python và 37 script JS. Cả 11 SQLite trong `work/` và `output/` qua kiểm cấu trúc và khóa ngoại. Kiểm model bằng `doctor` với profile 1107 đạt trên máy này.
- **Tiếp theo** tách hàm dựng trang khỏi ScriptUI, thử di chuyển project và binding sang đường dẫn Unicode, đo lặp RAM, swap và thời gian trên cùng bộ trang. Giữ kiểm thử OCR, clean, tên, xưng hô và bố cục theo thùy trong kế hoạch chất lượng.

## Lịch sử phát hành và kiểm thử

- **Mốc phát hành:** `v6.0.0`. Xem [thay đổi, số đo và các việc cần cải thiện](CHANGELOG.md#mmt-v600--2026-12-11).
- **Đã triển khai:** Series Memory/Character Manager `6455558`, provenance trong Context Inspector `01d1f51`, Local/Hybrid `7707f58` + `25e2930`, Reference Edition `47f22b2` + `d0f36b8` + `1ab57c7`, lối mở và bố cục `5f3819b`, mở project sẵn có qua hộp thoại Open, gợi ý thuật ngữ causal `9de57ff`, kiểm timeout supervisor `6f05fd9`.
- **Pre-scan và Story RAG:** opt-in tại Series Memory, gợi ý role từ OCR và alias trước trang, tóm tắt chapter nhiều nguồn, đưa bối cảnh đã duyệt vào Draft và Review. Có truy xuất theo cue hoặc E5 offline, nguồn hiển thị trong inspector.
- **Kiểm thử:** Pre-scan và Context Inspector đã chạy trong Photoshop native trên project tổng hợp Tập 2. E5 CPU dùng cache hiện có. Hồi quy xuyên chương/tập kiểm tên, thuật ngữ, hướng và mốc đổi xưng hô, nguồn lỗi thời, held-out và spoiler. Checkout 684 test Python + 37 script JS. ZIP 350 file dựng từ Git, giải nén đạt 677 test Python + 37 script JS.
- **Cần editor:** P2/Phase 1B, benchmark tên/thuật ngữ/xưng hô và bản đối chiếu có quyền, crop clean/screentone, 23 vùng min-size. P5 và P7 scan-ahead mặc định tắt. P4-A freeze.
- **Bị chặn hoặc còn thiếu:** checkpoint dịch local hợp lệ, gán vai từ hình và sinh tóm tắt tự động, native Apple Events timeout/recovery ở volume và Windows, quyền phân phối/thương mại balloon model. RH3 lịch sử 110/187. Strict Provider Replay BLOCKED.
- **Tiếp theo:** editor thử pre-scan và Story RAG trên bản sao có quyền, đối chiếu chất lượng dịch và các trường hợp OCR chưa ghi rõ vai. Dùng corpus đã đối soát để đo retrieval/clean/typeset, sau đó thử native supervisor và volume khi đủ điều kiện.
- **Rollback:** chọn commit tính năng và các commit phụ thuộc, revert theo thứ tự mới → cũ. Tắt opt-in trong profile nếu chỉ cần quay lại cấu hình trước đó. Backup SQLite và biên nhận editor được giữ riêng.

## Đợt 3 · Dàn chữ

- **Dàn theo thùy xếp dọc** mặc định tắt. Mẫu thật Vol 22 trang 189/B001 và hai mẫu tổng hợp giữ đúng một layer chữ chỉnh sửa được sau khi mở lại PDF. Đối chứng mapping đã lưu của cả Vol 22 giữ đủ 199 PDF và 1.177 layer chữ, với 53 trang cần xử lý ở mỗi cấu hình. Cần bộ kiểm chứng mới có đoạn đã gán theo thùy để đo hiệu quả dàn chữ.
- Quay lại **tối ưu thời gian xuất và bộ nhớ**. Trên 12 trang Vol 27 chịu tải 3,5 GiB, thời gian giảm từ 332,9 xuống 327,7 giây và swap ghi giảm 223 MiB. Đỉnh RAM gộp tăng từ 3.084 lên 3.400 MiB ở bước clean trang 042. Dùng lại cùng bộ trang để tách thời gian clean, dàn chữ và ghi PDF.
- Quay lại **chất lượng bản dịch**. Đo riêng người nói và người nghe trên mẫu có editor xác nhận. Chấm mù Carbon với cùng OCR và prompt, so tắt Story RAG với truy xuất exact trước khi đo thêm E5. Dùng mẫu mới để đánh giá đúng nghĩa, tên, xưng hô và kiểm việc lộ dữ kiện tương lai.

[Master Checklist](docs/implementation/MMT_MASTER_REQUIREMENTS_CHECKLIST.md) · [Hướng dẫn dùng](docs/runtime/upgrade-status.md)

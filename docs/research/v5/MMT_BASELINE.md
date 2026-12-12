# MMT V5 — Baseline sau P00

## Git và trạng thái triển khai

Xác minh ngày 10/12/2026. `HEAD`, `main` và `feat/clean-coverage-upgrade` cùng tại `3ea1760ee7339a673c7a0187ff28e2e116e5187e`. Ref `origin/main` lưu local là `7bac090`, kém 12 commit. Hai sửa sẵn có trong `manga_ai/translation/prompts.py` và `qa.py` cùng hai kế hoạch chưa track trong `docs/plans/` nằm ngoài baseline commit.

| Mốc | Trạng thái đã xác minh |
|---|---|
| SP0 · `7364618` | Implementation. Checkpoint ghi thời gian theo trang/nhóm, supervisor phân loại HTTP 402 để tạm dừng và tiếp tục có kiểm soát. |
| SP1 · `0d1a1c4` | Implementation. `detailed_mask` nhận giới hạn vùng, LaMa cache theo stage với ngắt khi áp lực bộ nhớ hoặc clean lỗi. Tesseract vẫn tạo box và confidence khi chưa có kết quả tương đương trong cache. Baberu dùng cache checksum và vẫn chạy ONNX CPU hai luồng. |
| SP2 · `a68a9c5` | Implementation. Visual OCR chọn vùng và gom lô. Cửa sổ dịch tối đa bốn trang, tách khỏi lô xuất Photoshop thích ứng 1/2/4 trang. Chu kỳ hai trang là một cấu hình chạy. |
| SP3 · `2846331` | Implementation cho JPEG RGB tương thích, không xoay EXIF. Worker chuẩn bị tối đa bốn trang kế tiếp trong lúc chờ dịch, publish theo thứ tự và xác minh nguồn bằng SHA-256. Mode L/CMYK và JPEG xoay đi qua Photoshop. |
| Clean · `ca2f667` | Implementation trong `art_draft`. `flat_ink.py` kiểm chứng nét mực trên nền phẳng trước CTD, có bảo vệ đầu và viền bóng. Nhánh clean giữ chữ Việt trong nhóm layer ẩn nếu vùng chưa xóa an toàn. `tone_screentone.py` đã có từ `7bac090`. `art_draft` thử gradient rồi screentone trước LaMa. |
| P00 · `3ea1760` | Commit chỉ thêm regression lô L/RGB, nguồn RGB và checkpoint grayscale cũ. Hành vi grayscale qua snapshot được giữ để bảo toàn kết quả. |

### Translation Engine

V4 local đã có WP0–WP5 theo thứ tự `e95ed6e`, `6f5cc14`, `0ae94c7`, `89717f5`, `4c9129b`, `501d5cd`. Có cache draft, rà tích hợp/retry, loại vùng `no_dialogue`, QA xác định, ngân hàng mẫu và rolling context theo revision trong project từng tập. Dữ liệu người nói/người nghe trong payload vẫn là `unknown`. Cast chưa giới hạn theo thời gian bị chặn. Story Memory qua tập, speaker attribution theo cảnh và RAG dịch vẫn là đề xuất nghiên cứu. E5 hiện nằm trong công cụ hỗ trợ đối chiếu văn bản, chưa vào đường dịch bộ nhớ truyện.

Panel rà soát đã gọi `translation_accept` sau khi lưu sửa chữ, khi có segment ID và run ID. Lỗi ghi về project hiện bị bỏ qua ở đường này. Việc nhập thay đổi từ tài liệu Photoshop sửa ngoài panel hoặc từ batch repair vẫn cần xác minh theo từng luồng ở R04. [Chỉ mục hàm và dòng](RESEARCH_INDEX.md#hệ-thống-mmt).

## Vol 35 — Số đo đã có

| Phép đo | Kết quả thực tế | Phạm vi |
|---|---|---|
| Production tại `2846331` | **1.753,2 s** tới checkpoint cuối. 27 PDF, 1 trang lỗi trong log, supervisor dừng ở cursor 28. | Lượt chạy dở dang, nguồn 183 trang. Các stage có thể chồng thời gian. |
| 27 trang đã xuất | Scan **413,79 s**, Baberu **87,36 s**, clean **181,16 s**, dàn chữ + lưu **230,74 s**. Trung vị dàn chữ + lưu **8,77 s/trang**. Tổng PDF **287,23 MiB**. | Chỉ tính trang có file PDF và trạng thái draft. Job bật PDF giữ layer, tắt PSD/PNG/JPG. |
| Dịch và rà production | 10 nhóm hoàn tất, lượt draft **223,41 s**, lượt rà **205,53 s** theo checkpoint. | Tổng thời gian theo mẫu nhóm, có thể chồng với khâu chuẩn bị trang. |
| Clean A/B | `art_draft` giảm **8,08 → 5,93 s/trang** trên 6 trang. | Replay CPU, cùng mapping và manifest, loại thời gian dàn chữ, xuất và API. |
| SP3 grayscale A/B | **182/183** JPEG là mode L. Đọc trực tiếp lệch tối đa **24/255** so với snapshot trên mẫu pixel. Trang 006 đổi 3 box và 1 quyết định auto-clean, trang 012 đổi 1 kết quả OCR. | So sánh quét offline 003/006/012 trên cùng cấu hình AI/MAGI/multiscale và Baberu. |
| MAGI CPU | Tải model **13,782 s**. Lần suy luận đầu **0,967 s**, bốn lượt warm **0,359–0,372 s/trang**. Detector transformer **2,215/2,425 s** trong profile 5 lượt. | Input phân tích 1.000×1.440, torch CPU hai luồng. MPS báo không khả dụng trong môi trường đo. |
| Lưu PDF giữ layer | **0,586–2,501 s**, trung vị **1,400 s** với Photoshop 26.11.7. | `MTA.saveCopy` trên 5 bản sao PDF đã có layer. Mở lại và so khớp cây layer, tên, loại và hiển thị. Tách khỏi phép đo dàn chữ + lưu production. |

Nguồn đo cục bộ · Tổng hợp checkpoint (`work/vol35-main-2846331.0rbErv/measure_vol35.py`) · Supervisor (`work/vol35-main-2846331.0rbErv/supervisor/supervisor_status.json`) · Clean A/B (`work/vol35-clean-coverage/AUDIT.md`) · Kết quả lưu PDF P00 (cục bộ). Số MAGI và grayscale dùng kết quả P00, không đo lại ở R00.

**Regression P00** · `2846331` qua 548 test Python và 30 script Node. `ca2f667` qua 555 và 31. Working tree trước khi commit test qua 556 test Python, gồm hai thay đổi dịch chưa commit. P00 kiểm tra SHA-256 của thư mục đầu ra Vol 35 trước/sau.

## Điểm nghẽn mở và hiệu lực audit cũ

| Kết luận audit | Xử lý tại R00 |
|---|---|
| Thời gian 5–6 giờ/tập, recycle nhiều và lỗi Vision ở Vol 31–34 | Giữ làm bằng chứng lịch sử của cấu hình cũ. Lượt Vol 35 dở dang chưa đủ để suy ra thời gian cả tập hay số phút tiết kiệm. Các mức giảm dự kiến trong audit là dự báo. |
| LaMa bị evict mỗi trang, CTD chạy mask toàn trang, HTTP 402 chạy tiếp | Lỗi thời ở baseline này. SP0–SP1 đã thay điều kiện dừng, giữ cache theo stage và giới hạn CTD theo vùng chọn. Hiệu năng phần clean khó còn dao động theo trang. |
| Mọi JPEG phải mở hai lần, Tesseract luôn bị chạy thừa, export mặc định hai trang ở 16 GiB | Đã đổi. SP3 bỏ snapshot cho tập con RGB tương thích, đồng thời Vol 35 gần như toàn L vẫn qua snapshot. SP1 tái dùng OCR có bằng chứng. SP2 cho batch mặc định 4 ở 16 GiB và giảm khi cần. |
| MAGI chạy CPU và scan chậm | CPU còn đúng. Số đo P00 tách tải lạnh khỏi suy luận warm. Chưa có phép đo chứng minh MAGI warm chi phối toàn bộ scan. |
| PDF giữ layer là bottleneck | Khâu tổng hợp dàn chữ + lưu đáng đo thêm. Replay 5 PDF mới tách được phần lưu trên các bản đã dàn chữ, chưa tách production stage hay chi phí copy/fallback. |
| Thiếu bộ nhớ liên tập, speaker/addressee chưa xác định, thiếu sync sửa tay | Hai điểm đầu còn đúng. Mô tả thiếu sync toàn bộ quá rộng vì panel rà soát có đường ghi về project. R04 kiểm tra độ tin cậy và sửa tay ngoài panel. |

Các vấn đề backend MAGI, tương đương grayscale và profiling PDF phức tạp đã được chuyển Astra High trong P00. R01 tiếp nhận bằng chứng để thiết kế phép đo, chưa chọn kiến trúc.

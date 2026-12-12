# Nghiên cứu và trạng thái MMT V6

Cập nhật ngày 13/12/2026 trên nhánh `main`. [Hướng dẫn bật tính năng](../runtime/upgrade-status.md) · [Nhật ký thử nghiệm](../../MMT_PROGRESS.md) · [Kế hoạch và tiêu chí nghiệm thu](../plans/MMT_TRANSLATION_CONTEXT_ROADMAP.md)

**Kết luận hiện tại**. Ngữ cảnh đã đến nhiều bóng hơn. Chưa đo được mức giảm ổn định 20% lỗi dịch trên mẫu mới. Giữ QA v7.4 và các lựa chọn nâng cao ở Beta. Khi thử Story RAG, ưu tiên Exact trước E5. Kiểm tra người nghe và các dữ kiện chờ duyệt trước khi dịch cả tập.

## Từ trang truyện đến bản xuất

1. Phát hiện vùng chữ và OCR đọc nguồn. Người biên tập xác nhận câu Nhật. Nhận diện vai từ ảnh bằng MAGI chạy theo yêu cầu.
2. Bộ lọc cảnh chọn câu trước. Series Memory lấy dữ kiện theo bộ, tập, vị trí và vai đã duyệt. Story RAG có thể bổ sung trích đoạn có nguồn từ trước vị trí đang dịch. Các gợi ý đang chờ duyệt chưa được dùng làm dữ kiện.
3. Draft dịch theo nhóm. Integrated Review có thể kiểm lại bản nháp. QA cảnh báo các vấn đề còn lại. Kiểm tra trong **Xem context nhóm** để phân biệt dữ kiện dự kiến và nội dung đã gửi. Biên nhận chỉ chứng minh dữ kiện đến API.
4. Clean xử lý điểm ảnh qua mặt nạ chữ riêng. Dàn chữ tiếng Việt trên layer chỉnh sửa được trong Photoshop. Kiểm tra đầu ra và checkpoint trước khi chạy tiếp.
5. Sửa nghĩa đã duyệt có thể tạo đề xuất mới. Biên tập viên duyệt riêng trước khi đưa vào bộ nhớ. Việc tổng hợp này không thay đổi trọng số model.

## Bằng chứng theo đợt

| Đợt | Phép kiểm | Kết quả và giới hạn |
|---|---|---|
| 0–1 · Dữ kiện và biên nhận | 66 bóng Vol 36, vai gán tay | Khi thêm ngữ cảnh, hai lượt Carbon giảm từ 13 và 14 xuống 4 và 5 bóng bị gắn lỗi. Đợt 1.5 cùng dữ kiện cũng đạt 4 và 5. Chưa tách được tác động riêng của từng thành phần. |
| 2 · Chọn câu theo cảnh | 180 bóng Vol 31–33, API giả lập | Giữ 26/26 liên kết ở Draft và Review. Giảm 17,57–21,48% số ký tự tùy giới hạn. Chưa suy ra mức tiết kiệm tiền hoặc mức tăng chất lượng dịch. |
| 3 · Vai từ ảnh | 180 vùng Vol 31–33, 32 mẫu nhân vật gán tay | Trong các gợi ý chấm được, đúng 54/58 người nói và 15/17 người nghe. Trên toàn bộ 128 cặp cần xác định, đúng trọn cặp 15/128. Còn 139 vùng cần rà. |
| 4 · Tóm tắt và sửa tay | 9 nguồn duyệt mô phỏng, 171 vùng còn lại | Số người nghe đúng tăng 13 → 14. Cặp đúng vẫn 13 và vẫn còn 132 vùng cần xem. Chưa kiểm chứng trên truyện khác. |
| 5 · Tắt / Exact / E5 | Giữ Series Memory ở cả ba cấu hình, thử ngoại tuyến | Dữ kiện đúng lần lượt 4/8, 8/8 và 8/8. Cả ba đều giữ 3 tên và 1 quy tắc xưng hô. Phần tăng là 4 tóm tắt. Chỉ 5/171 bóng cần dữ kiện. E5 có thể trả thêm liên kết thừa ở nhóm dài. |
| 1.5 · Quay lại QA | v7.2 đến v7.4 | Thêm sửa có lịch sử sau Review, phân biệt lời kể và độc thoại, kiểm đổi người nghe, tên công ty và tiếng lóng. Kết quả đối chứng mới ở dưới. |

Các đợt 3–5 dùng lại mẫu phát triển. Không cộng số bóng giữa các đợt để tính độ chính xác chung. Kiểm tra riêng nhầm tên Ajisawa với Shinjuku trên 1.486 bóng đã lưu xử lý được 50/52 trường hợp. Vol 32 trang 155/B007 và 170/B005 còn cần xem.

## Carbon chấm mù QA v7.4

Dùng bản sao The Chef Vol 29 trang 011–024. Khóa 85 ID, trong đó 72 bóng có chữ và 13 bóng chỉ có dấu. Giữ câu Nhật, vai đã rà, prompt hệ thống và dữ liệu bộ nhớ ban đầu. Cả hai nhánh bật Exact. So sánh toàn bộ thay đổi từ schema 2 lên 11, bao gồm hướng dẫn và lựa chọn dữ kiện theo bóng. Không có bóng nào kích hoạt riêng nhóm quy tắc mới `turn_checks`.

Carbon dịch, Review và chấm hai lượt trên cùng cặp bản dịch. Đảo nhãn X/Y theo bóng và thứ tự danh sách chấm ở lượt hai. Mỗi bóng có lỗi tính một lần mỗi nhánh mỗi lượt. [Mã kiểm phiếu](../../tools/blind_review.py) kiểm ID, bằng chứng và bất đồng. Cùng một model chấm hai lần nên vẫn cần đánh giá độc lập.

| Đợt 1 → v7.4 | Nghĩa | Tên | Xưng hô | Bóng bị gắn lỗi | Mức giảm |
|---|---:|---:|---:|---:|---:|
| Lượt đầu | 3 → 3 | 0 → 0 | 1 → 1 | 4 → 4 | 0% |
| Đảo nhãn | 2 → 1 | 0 → 0 | 0 → 1 | 2 → 2 | 0% |

- Số bóng nhận dữ kiện Series Memory tăng 75 → 81, Story RAG 65 → 78, cả hai 62 → 78. Cờ cần duyệt của tool giảm 18 → 12. Vẫn có 10 bóng thiếu một phần dữ kiện yêu cầu.
- Có 6 bóng bất đồng giữa hai lượt. Cả hai lượt bỏ sót lỗi hiểu nhầm đối tượng của hành động ở 013/B002. Bản mới còn sai sắc thái cảm thán ở 022/B002. Thiếu lỗi tên trong mẫu nên chưa thể kết luận hiệu quả kiểm tên.
- Hồi quy riêng trên 43 bóng chọn lọc Vol 30 có 7 đề xuất biên tập, hai cách đọc tên công ty chưa xác minh. Nháp nhóm 035 trả về `qwen3.8-flash` dù yêu cầu Carbon. Tách Vol 30 khỏi điểm đối chứng. Cả 42 lượt Vol 29 trả về Carbon.
- Tổng 48 lượt gồm 6 lượt hồi quy và 42 lượt đối chứng, ước tính 4.800 đồng theo giá tuyến lúc chạy. Chưa đối soát số dư. Các số đo này không bảo đảm chi phí cho tập khác.

## Việc còn mở trước khi đổi mặc định

1. Tăng số cặp vai xác định được khi người nghe ngoài khung, chuyển khung hoặc đổi người nghe trong cùng bóng. Kiểm tra cả trường hợp nên để trống.
2. Chấm độc lập các lỗi hai bản cùng mắc, đặc biệt chủ thể và đối tượng hành động. Dùng cảnh mới có tên công ty, tiếng lóng và xưng hô đổi chiều.
3. Đo riêng dữ kiện thừa, thiếu, lẫn bộ và sai thời điểm. Cảnh báo khi model thực trả khác model yêu cầu. Đo thời gian duyệt và chi phí trên mỗi bóng.
4. Tiếp tục kiểm tra clean sát nét tranh, dàn nhiều thùy, RAM và swap khi chạy cả tập. Đo lại khả năng mở và sửa layer, ngắt khi ghi và chạy tiếp qua cầu nối desktop.

## Tài liệu tra cứu

- [Nghiên cứu V5 và đối chiếu nguồn](v5/RESEARCH_INDEX.md) · [Ngữ cảnh và RAG](v5/R02_CONTEXT_MEMORY_RAG.md) · [OCR và clean](v5/R03_VISION_CLEAN_RESEARCH.md) · [Chất lượng thành phẩm](v5/R04_PRODUCTION_QUALITY.md)
- [Các báo cáo triển khai](../implementation/) · [Kiểm tra giấy phép model](../implementation/LICENSE_RESOLUTION_REPORT.md) · [Benchmark dịch V4](../implementation/TRANSLATION_V4_BENCHMARK_REPORT.md) · [Kiểm tra toàn vẹn đầu ra](../implementation/RH3_OUTPUT_INTEGRITY_AUDIT.md)
- [Các kế hoạch kiểm thử](../plans/) · [Rà soát trước khi tách app](../plans/MMT_PRE_DESKTOP_AUDIT.md) · [Kế hoạch desktop xuất PSD và Photoshop PDF](../plans/MMT_DESKTOP_EXPORT_PLAN.md)

Báo cáo cũ ghi nhận trạng thái tại từng mốc. Các tham chiếu `work/` là bằng chứng cục bộ, gồm bản sao, ảnh, SQLite và phản hồi API. Kho mã chỉ cung cấp báo cáo tổng hợp. App riêng vẫn ở giai đoạn kế hoạch. Phương án đầu dùng Photoshop đã cài để ghi và kiểm tra layer.

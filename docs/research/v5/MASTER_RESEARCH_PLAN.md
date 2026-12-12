# MMT V5 — Kế hoạch nghiên cứu

R00 · 10/12/2026. Baseline là local `main` tại `3ea1760` sau P00. Chương trình tìm các cải tiến có thể kiểm chứng trên quy trình dịch và dàn chữ hiện có của MMT. [Baseline](MMT_BASELINE.md) · [Chỉ mục nguồn và giấy phép](RESEARCH_INDEX.md).

## R01–R05

| Phiên | Câu hỏi ưu tiên | Kết quả cần có |
|---|---|---|
| **R01 — Performance Engineering** | JPEG grayscale có thể đạt tương đương snapshot Photoshop không? MAGI tốn bao nhiêu ở khâu tải và suy luận? Tách được thời gian dàn chữ, lưu PDF và recycle không? | Phép đo cold/warm, wall time/RSS theo stage, so sánh trên cùng trang và checkpoint. Kiểm tra resume và layer khi mở lại. |
| **R02 — Story Memory, Context và RAG** | Bằng chứng nào đủ để đưa xưng hô có hướng, mốc thời gian và sửa tay đã duyệt vào ngữ cảnh? Retrieval có cải thiện so với rolling context hiện tại không? | So sánh baseline, truy xuất theo quy tắc và embedding nếu cần. Đo lỗi người nói/xưng hô, rò nội dung tương lai, độ phủ và lượng context. |
| **R03 — OCR, Computer Vision và Clean** | Vision chọn lọc, đối chiếu OCR và khôi phục screentone có cải thiện vùng khó so với SP1–SP3 và `ca2f667` không? | Đối chiếu theo vùng về độ đúng OCR, box và thứ tự đọc, nét chữ sót, nét vẽ bị xóa và trạng thái layer cần duyệt. |
| **R04 — Production Quality, Human Feedback và Typesetting** | Sửa tay nào được ghi nhận và tái sử dụng an toàn? Cần cải thiện khâu nào trong kiểm lỗi, font fallback và dàn chữ? | Kiểm tra vòng sửa–lưu–mở lại–ghi về project, xung đột revision, lỗi dấu/font, thời gian duyệt trên 100 bubble và khả năng sửa layer. |
| **R05 — Phản biện và chốt kiến trúc** | Hạng mục nào đủ bằng chứng để đưa vào V5? Các lựa chọn còn lại có thể trì hoãn đến khi nào? | Quyết định có căn cứ về tương thích checkpoint, phạm vi tích hợp, giấy phép từng thành phần, thứ tự triển khai và điều kiện rollback. |

## Quy tắc ra quyết định

- R01–R04 phân tích sâu tối đa **5–7 cải tiến mỗi phiên**. Các mục khác ghi ngắn vào backlog **Defer** hoặc **Reject**, kèm lý do. Tra cứu và cập nhật bằng chứng hiện có trước khi đo hay viết lại.
- Mỗi mục ghi baseline và đối chứng, commit, file, hàm và dòng, phạm vi/phương pháp đo, ảnh hưởng chất lượng, chi phí và điều kiện giấy phép. Gắn riêng trạng thái **Implementation**, **Prototype**, **Roadmap** hoặc **Đề xuất mới**. Ghi rõ số **đã đo**, **dự báo** và **giả thuyết**.
- **Adopt** khi có thể dùng thành phần với giấy phép và kết quả phù hợp. **Adapt** khi cần triển khai phù hợp MMT từ một ý tưởng hoặc nguồn được phép. **Benchmark** khi còn thiếu đối chứng. **Defer** khi thiếu dữ liệu, quyền hoặc điều kiện tích hợp. **Reject** khi vi phạm ràng buộc hoặc làm giảm chất lượng. Ưu tiên kết quả trên MMT và corpus của MMT.
- Dùng fixture, cache và log sẵn có. Đối với chất lượng dịch, khởi đầu từ manifest mẫu vàng và bản đã duyệt trong chỉ mục. Khi so tốc độ, ghi commit, cấu hình, số trang, cold/warm và phần công việc chồng thời gian.
- Nghiên cứu ở chế độ chỉ đọc ngoài ba tài liệu R00. Mọi thử nghiệm sau này phải bảo toàn dữ liệu, checkpoint và layer. Không sửa production code, commit, push, merge, gọi API tốn phí hoặc gửi dữ liệu manga riêng tư khi chưa được phép.

R00 hoàn tất khi có baseline sau P00, bằng chứng Vol 35, chỉ mục mã nguồn và giấy phép để R01–R05 tra cứu. Quyết định tích hợp thuộc R05.

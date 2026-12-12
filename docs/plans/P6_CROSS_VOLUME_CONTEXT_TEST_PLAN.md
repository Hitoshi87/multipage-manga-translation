# P6 · Ngữ cảnh dịch xuyên chương và xuyên tập

## Kết quả mong muốn

Khi dịch hoặc dịch lại một trang, MMT gợi đúng tên, thuật ngữ và cách xưng hô đã được xác nhận ở các chương hoặc tập trước của cùng bộ. Kết quả truy xuất chỉ dùng dữ kiện người đọc đã có thể biết tại trang đích. Mỗi mục đưa vào ngữ cảnh có thể truy lại bằng chứng và quyết định duyệt.

## Thử nghiệm đầu tiên

Thử bằng chức năng tra cứu offline trên fixtures tổng hợp và sau đó trên bản sao có dữ kiện thật đã được editor duyệt. Đầu vào gồm series, edition, thứ tự chương/tập/trang, tập các vùng đích và danh tính người nói/nghe nếu có. Đầu ra là các mục đủ điều kiện, bằng chứng và lý do loại mục. Bước này dùng để kiểm phạm vi P6-A/B trước khi nối vào Draft hoặc Integrated Review theo P6-C.

- **P6-A.** Dữ kiện có ID ổn định, phiên bản bằng chứng, trạng thái duyệt, nơi tiết lộ lần đầu và khoảng hiệu lực. Định danh vị trí dựa vào thứ tự trang đã xác minh của edition. Giữ lịch sử khi sửa OCR, đổi thứ tự hoặc thu hồi quyết định.
- **P6-B.** Ưu tiên tra chính xác tên/alias, thuật ngữ và xưng hô có hướng. Mỗi luật xưng hô cần cả hai vai đã xác nhận. Giữ ca có xung đột hoặc thiếu mốc trong hàng đợi editor. Chỉ đưa dữ kiện có mốc tiết lộ trước vùng đích sớm nhất trong nhóm.
- **P6-C.** Khi được mở khóa, Draft và Integrated Review dùng cùng snapshot dữ kiện, tối đa 512 token bổ sung. Cache phụ thuộc revision của snapshot. Kiểm lại bằng chứng trước khi ghi kết quả. Dùng V4 hiện hành khi kho dữ kiện không khả dụng.

Embedding là đối chứng bổ sung sau khi đo baseline tra chính xác. Xếp hạng trên các ứng viên đã qua bộ lọc series, edition, thời điểm, phiên bản và duyệt. Ghi riêng ca embedding tìm được dẫn chứng đúng và ca lấy nhầm ngữ cảnh. P8 tiếp tục là ghép bản dịch tham chiếu theo edition trong roadmap R05.

## Các ca nghiệm thu

| Ca | Kết quả yêu cầu |
|---|---|
| Tập 5 đã có tên được duyệt, sang tập 6 xuất hiện lại | Trả tên đã duyệt cùng ID bằng chứng và revision nếu edition và mốc đọc khớp. |
| Dịch lại trang 120 sau khi editor đã xem trang 180, tình tiết lộ ở trang 152 | Tra cứu cho trang 120 loại dữ kiện từ trang 152. |
| Một nhóm có đích ở cả trước và sau tiết lộ | Context chung theo đích sớm nhất. Ghi nhận các mục bị loại vì cutoff trong log test. |
| A gọi B và B gọi A khác nhau, hoặc thiếu một vai | Trả đúng chiều khi đủ hai vai. Giữ unknown khi thiếu vai. |
| Sửa OCR, thu hồi duyệt hoặc đổi thứ tự đọc | Dữ kiện phụ thuộc trở thành stale. Snapshot cũ không được dùng cho lần dịch mới. |
| Nhập lặp quyết định, tên trùng giữa hai edition hoặc hai bằng chứng xung đột | Nhập idempotent. Giữ kho theo edition và chuyển xung đột cho editor. |
| Đo ảnh hưởng dịch | So V4 với tra cứu chính xác trên cùng nguồn và profile. Đếm lỗi tên/xưng hô, số ca đủ điều kiện, rò rỉ tình tiết, token và phút sửa. Mốc R05 là giảm ít nhất 20% lỗi tên/xưng hô ở nhóm đủ vai sau khi khóa phương án. |

## Điều kiện triển khai

P6 production vẫn theo cổng hiện hành. P2 Pilot cần xác nhận dữ liệu editor đi được vào prompt và giúp phần glossary/ledger chưa xử lý. Phase 1B cần cho thấy lỗi tên, thuật ngữ hoặc xưng hô xuyên chương/tập chiếm ít nhất 25% lỗi Critical + Major sau Integrated Review. Phê duyệt thử nghiệm offline bằng fixture tổng hợp có thể được xem riêng. [Remaining Work Inventory](../research/v5/REMAINING_WORK_INVENTORY.md) · [Audit thiết kế Causal Character Memory](../implementation/PRODUCTION_READINESS_AUDIT.md)

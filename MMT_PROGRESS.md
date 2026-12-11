# MMT V6 · Tiến độ local

- **HEAD làm việc:** `codex/mmt-current` trong thư mục gốc. Mốc code trước commit tài liệu `1ab57c7`, RC gốc `674244f`, main `08ce32f`.
- **Đã triển khai:** Series Memory/Character Manager `6455558`, provenance trong Context Inspector `01d1f51`, Local/Hybrid `7707f58` + `25e2930`, Reference Edition `47f22b2` + `d0f36b8` + `1ab57c7`, lối mở và bố cục `5f3819b`, mở project sẵn có qua hộp thoại Open, gợi ý thuật ngữ causal `9de57ff`, kiểm timeout supervisor `6f05fd9`.
- **Pre-scan và Story RAG:** opt-in tại Series Memory, gợi ý role từ OCR và alias trước trang, tóm tắt chapter nhiều nguồn, đưa bối cảnh đã duyệt vào Draft và Review. Có truy xuất theo cue hoặc E5 offline, nguồn hiển thị trong inspector.
- **Kiểm thử:** Pre-scan và Context Inspector đã chạy trong Photoshop native trên project tổng hợp Tập 2. E5 CPU dùng cache hiện có. Hồi quy xuyên chương/tập kiểm tên, thuật ngữ, hướng và mốc đổi xưng hô, nguồn lỗi thời, held-out và spoiler. Checkout 684 test Python + 37 script JS. ZIP 350 file dựng từ Git, giải nén đạt 677 test Python + 37 script JS.
- **Cần editor:** P2/Phase 1B, benchmark tên/thuật ngữ/xưng hô và bản đối chiếu có quyền, crop clean/screentone, 23 vùng min-size. P5 và P7 scan-ahead mặc định tắt. P4-A freeze.
- **Bị chặn hoặc còn thiếu:** checkpoint dịch local hợp lệ, gán vai từ hình và sinh tóm tắt tự động, native Apple Events timeout/recovery ở volume và Windows, quyền phân phối/thương mại balloon model. RH3 lịch sử 110/187. Strict Provider Replay BLOCKED.
- **Tiếp theo:** editor thử pre-scan và Story RAG trên bản sao có quyền, đối chiếu chất lượng dịch và các trường hợp OCR chưa ghi rõ vai. Dùng corpus đã đối soát để đo retrieval/clean/typeset, sau đó thử native supervisor và volume khi đủ điều kiện.
- **Rollback:** chọn commit tính năng và các commit phụ thuộc, revert theo thứ tự mới → cũ. Tắt opt-in trong profile nếu chỉ cần quay lại cấu hình trước đó. Backup SQLite và biên nhận editor được giữ riêng.

[Master Checklist](docs/implementation/MMT_MASTER_REQUIREMENTS_CHECKLIST.md) · [Hướng dẫn dùng](docs/runtime/upgrade-status.md)

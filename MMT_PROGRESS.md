# MMT V6 · Tiến độ local

- **HEAD làm việc:** `codex/mmt-current` trong thư mục gốc. Mốc code trước commit tài liệu `1ab57c7`, RC gốc `674244f`, main `08ce32f`.
- **Đã triển khai:** Series Memory/Character Manager `6455558`, provenance trong Context Inspector `01d1f51`, Local/Hybrid `7707f58` + `25e2930`, Reference Edition `47f22b2` + `d0f36b8` + `1ab57c7`, lối mở và bố cục `5f3819b`, mở project sẵn có qua hộp thoại Open, gợi ý thuật ngữ causal `9de57ff`, kiểm timeout supervisor `6f05fd9`.
- **Kiểm thử:** Photoshop native mở các hộp thoại V6 và chạy inspector trên fixture tổng hợp. Save/reopen PSD và PDF native, giữ một layer chữ editable mỗi bản. E5 CPU chạy từ cache, có đối chứng tổng hợp và smoke vào P8. Checkout 673 Python + 37 JS. Source bundle dựng từ Git sạch và kiểm riêng sau khi giải nén.
- **Cần editor:** P2/Phase 1B, benchmark tên/thuật ngữ/xưng hô và bản đối chiếu có quyền, crop clean/screentone, 23 vùng min-size. P5 và P7 scan-ahead mặc định tắt. P4-A freeze.
- **Bị chặn hoặc còn thiếu:** checkpoint dịch local hợp lệ, Story RAG/pre-scan tự động, native Apple Events timeout/recovery ở volume và Windows, quyền phân phối/thương mại balloon model. RH3 lịch sử 110/187. Strict Provider Replay BLOCKED.
- **Tiếp theo:** hoàn thành lượt editor trên bản sao có quyền. Dùng corpus đã đối soát để đo retrieval/clean/typeset, sau đó thử native supervisor và volume khi đủ điều kiện.
- **Rollback:** chọn commit tính năng và các commit phụ thuộc, revert theo thứ tự mới → cũ. Tắt opt-in trong profile nếu chỉ cần quay lại cấu hình trước đó. Backup SQLite và biên nhận editor được giữ riêng.

[Master Checklist](docs/implementation/MMT_MASTER_REQUIREMENTS_CHECKLIST.md) · [Hướng dẫn dùng](docs/runtime/upgrade-status.md)

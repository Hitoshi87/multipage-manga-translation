# MMT · Release Candidate Manifest · 11/12/2026

- Baseline main `08ce32f14f6e1ef1dc8c68fc208272555f070222`
- Audit HEAD `2e47281e68f6765dc50678bd0db2379eed9316f3`
- Integration branch local `codex/mmt-final-integration`
- Stack được duyệt kết thúc ở `ec3ad99`. Tool editor độc lập `ab8f082736e532d5b6a11eddadda6729a3c65b21`. SHA báo cáo tra bằng `git log -1 -- docs/implementation/MMT_RELEASE_CANDIDATE_MANIFEST.md`.

| Thứ tự | SHA nguồn | SHA trên RC | Phạm vi |
|---:|---|---|---|
| 1 | `125b9e7` | `cfe95c2` | Series Memory SQLite |
| 2 | `6eee0d8` | `b729219` | Causal retrieval |
| 3 | `37b7d98` | `5d21396` | V4 opt-in |
| 4 | `328bdb3` | `e55c583` | P8 candidate |
| 5 | `307dd68` | `4ffdf84` | Replay harness |
| 6 | `4b8ada0` | `5688e96` | Loopback adapter |
| 7 | `2d62467` | `59d46b3` | Pre-scan offline |
| 8 | `956cc7c` | `631affb` | Memory benchmark và interval |
| 9 | `57c1e87` | `3b9cdbd` | SQLite interruption |
| 10 | `cc5950b` | `4922997` | Evidence locator, publish guard và restore |
| 11 | `e923228` | `51f4326` | Secondary evidence stop |
| 12 | `00d862d` | `5e94203` | Replay schema và redaction |
| 13 | `1cd5de0` | `f52d371` | HTTP response closure và cross-package regression |
| 14 | `bd76173` | `ec3ad99` | P2 record-only và local error contract |

Commit `6d71c33` giữ trong nhánh audit để nghiên cứu P9. Các commit tài liệu audit `c87697d` và `2e47281` không nằm trong stack. Native export timeout được ghi ở báo cáo riêng của RC.

## Source ZIP và rollback

Source ZIP cuối **342 entry**. SHA-256 `738f5cccf04debc74c0e3ae497d2561e862475c3e91bd6e82f5da0818984048a`. 1.650.969 byte nén và 4.449.262 byte nguồn. ZIP CRC, SHA từng entry và đọc chạy độc lập đạt. Bản ZIP được tạo trong thư mục tạm, ngoài Git. Source allowlist không bao gồm ZIP sinh ra, dữ liệu editor, báo cáo nội bộ hay model weights.

Chỉ rollback code khi cần. Trên nhánh thử từ candidate, `git revert` theo thứ tự từ mới nhất về cũ nhất. Nếu chỉ cần bỏ công cụ editor, đảo tài liệu đi kèm rồi `ab8f082`. Nếu cần bỏ toàn bộ dòng RC, đảo cả 14 commit theo bảng từ dưới lên sau các tài liệu và tool. Đã thử revert các commit kỹ thuật trong clone tạm, cây Git trùng baseline. Luôn giữ bản backup kho SQLite trước đổi version; thao tác rollback code quản lý riêng khỏi project và quyết định editor.

[Báo cáo tích hợp và test ID](MMT_FINAL_INTEGRATION_REPORT.md) · [Hướng dẫn editor](MMT_EDITOR_EVALUATION_WORKFLOW.md)

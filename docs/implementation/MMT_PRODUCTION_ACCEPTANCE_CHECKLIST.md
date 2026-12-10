# MMT · Production Acceptance Checklist

| Hạng mục | Phân loại | Điều kiện đóng |
|---|---|---|
| Stack 14 commit + tool editor | Có thể nghiệm thu ở mức tích hợp local | Bản sao sạch, 662 Python/37 JS, ZIP giải nén 655 Python/37 JS. Quyết định merge/push riêng. |
| P2 / Phase 1B | Cần editor | 25 mục P2 và 120 bóng development do editor thực hiện. Khóa held-out 116 như cũ. |
| P6 exact/causal | Cần dữ liệu thật và editor | Duyệt bằng chứng theo revision, chấm tên, vai, thuật ngữ và spoiler; xác nhận hai nhánh cùng model/prompt/source. |
| P8 | Cần dữ liệu thật, editor; cần code nếu nối P2 | Cặp reference có quyền, nhãn đúng/sai/unmatched/split-merge, đủ edition và region. Hàng chờ offline đã dùng được. |
| Story RAG | Nên hoãn | Đo exact/causal và xác nhận quyền corpus trước khi thiết kế production ranking. |
| Semantic Retrieval | Cần dữ liệu thật, editor và code trước rollout | Bằng chứng E5 trước đó là smoke synthetic. Cần lợi ích trên holdback tự chọn mới và kiểm chống spoiler. |
| Multi-lobe Typesetting | Cần thêm code và Photoshop native | Đối chứng shape, text editable và bố cục; chỉ bổ sung khi có lý do đo được. P4-A freeze. |
| Min-size recovery | Cần editor và Photoshop native | Chấm các vùng dưới min-size trên font/khung thật, preserving bounds, dấu, nghĩa và readability. |
| FFT Screentone | Cần dữ liệu thật và editor | Đủ mẫu screentone, ca biên/nét và đối chứng seam trước promotion. |
| P5 Ink Clipping | Nên hoãn promotion | Cần validation mới và review bảo toàn hình ảnh. Experimental mặc định tắt. |
| P9 Block Inpainting | Hoãn | Candidate cũ tăng sai số screentone. Không đưa harness P9 vào stack RC. |
| Local LLM | Cần model | Model có quyền, checksum, host loopback, chạy model thật và đo chất lượng/usage/RAM. |
| Character Pre-scan | Cần thêm code, dữ liệu thật và editor | API offline hiện hữu; xác thực attribution và revision, đo quan hệ/xưng hô, thử nối sau khi role review đạt. |
| Replay Recorder | Có thể nghiệm thu harness offline | Strict Provider Replay vẫn thiếu response gốc khớp request và revision. |
| Native integration smoke | Cần Photoshop native | Snapshot, overlay clean của vùng chỉ định và replay pass; export timeout, cần phiên Photoshop rảnh để tái lập export, receipt và bảo toàn manual edit. |
| Full-volume recovery | Cần Photoshop native và dữ liệu hợp lệ | Chạy các fault case còn thiếu tách sandbox, smoke output trước. Chưa freeze ứng viên hoặc chạy lại Vol 27. |
| Windows native | Cần môi trường Windows | Cài đặt, paths, worker, locks và Photoshop save/reopen bằng máy Windows thật. |
| Quyền balloon model | Release blocker cho phân phối hoặc thương mại | Xác nhận quyền trên đúng revision/checksum. Không coi source ZIP pass là quyền phát hành weight. |

[Hướng dẫn editor](MMT_EDITOR_EVALUATION_WORKFLOW.md) · [Báo cáo tích hợp](MMT_FINAL_INTEGRATION_REPORT.md)

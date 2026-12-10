# Hướng dẫn nâng cấp và trạng thái kiểm thử MMT

## Chạy và kiểm tra sau khi cập nhật

1. Làm theo [hướng dẫn cài đặt](installation.md), tạo môi trường Python riêng và chạy `doctor` trước khi dùng Photoshop. Model được quản lý riêng theo manifest và checksum. Xem [thông báo về model](../../models/NOTICE.md) trước khi tải hoặc sử dụng.
2. Mở `Photoshop_Typeset.jsx` trong Photoshop. Dùng **Mở TXT/DOCX/XLSX** cho một file hoặc **Thư mục bản dịch** cho một nhóm file. Thử trước với vài trang trên bản sao có source, project và đầu ra riêng.
3. Khi resume, giữ cùng thư mục nguồn và đầu ra. Nếu MMT báo cần đối soát, hãy giữ PDF, sidecar và checkpoint cũ. Đối chiếu mapping, nguồn và chỉnh sửa tay trước khi thử phát hành lại trang.
4. Trước khi gửi log hỗ trợ, kiểm tra thông tin nhạy cảm trong `worker.log`, request/response JSON, project, checkout chấm mù, P1 trace và HTML. Các nhánh chẩn đoán đã kiểm có lọc credential. Artifact lịch sử và dữ liệu người dùng vẫn cần rà soát.

Từ checkout phát triển trên macOS hoặc Linux, sau khi cài dependency và Node.js:

```sh
.venv/bin/python -m unittest discover -s tests -q
for test in tests/test_*.js tests/chapter_dialog.js; do
    node "$test" || exit 1
done
```

Trên máy kiểm thử Apple Silicon, một lượt Python có thể in `OK` rồi chờ ONNX Runtime đóng telemetry. Khi gặp hiện tượng này, chạy lại bằng entry point Python có tên file và gọi `onnxruntime.disable_telemetry_events()` trong riêng tiến trình test trước khi gọi unittest. [Kiểm tra Photoshop native](../validation/photoshop-smoke.md)

## Các mốc nâng cấp đã có

| Mốc | Thay đổi và bằng chứng |
|---|---|
| H0, P2-A và P2-B | Duyệt nghĩa/lettering có ý định riêng, importer sửa tay theo region và revision, cùng dialog trong Photoshop. Pilot 25 ứng viên chờ editor. |
| P1, P3 và P7 | Trace theo stage và OCR có provenance. P7 snapshot scan-ahead vẫn opt-in, với mức giảm 8,97% ở ranh giới thử đã đo. |
| P4-A | Planner tiếng Việt có phần từ ghép và quy tắc ngắt kế thừa từ Lilybeta với attribution MIT. Parity Python và ES3 đạt 118/118. Native placement đạt 229/230. |
| Translation V4 Phase 1B | [Công cụ chấm mù](../../tools/phase1b/README.md) chạy local, hỗ trợ 120 bóng development. Tập xác nhận 116 bóng cần cách ly cho đến sau freeze. |
| RH1 và RH2 | Source bundle theo allowlist và kiểm held-out fail-closed. RH2 có 8/8 wheel reproducibility trên hai venv Apple Silicon, installer Auto trên venv thứ ba, Auto cache 16/16 và CPU fallback. All cache 27/28, thiếu AOT tùy chọn. |
| RH3 Output Integrity | Gate kiểm vùng bắt buộc, mapping, PDF/sidecar, revision và layer trước khi xác nhận. Preview, partial và output stale có trạng thái riêng. |
| Native Export 086 và Vol 34/115 | Viền native trên nhóm giải quyết lỗi Save a Copy −1 tái lập trong hai fixture. 086 có sáu text layer và 115 có ba. Đối chứng 115 tái lập lỗi khi chuyển viền sang trực tiếp trên B003. |
| P5 experimental | Adaptive Mask Refinement thử nghiệm cho từng request `art_draft`. Mặc định tắt. Phục hồi hai trang development, 0/12 trang validation cải thiện, 36/38 vùng còn bị chặn. |
| XLSX và recovery | Bridge native macOS nhận tệp XLSX lẻ và thư mục Unicode. Canary và regression kiểm các đường lọc lỗi provider, checkpoint, HTML, worker log và P1 trace cùng save failure, cancel, mất ACK, stale source và cleanup. Full suite trên máy phát triển đạt 623 Python và 37 script JS. |

## Lỗi và điều kiện còn mở

| Hạng mục | Trạng thái hiện tại |
|---|---|
| Vol 27 và RH3 | Lượt chuẩn có 110/187 PDF verified. Smoke mới kiểm tra 086 verified, 007 và 110 tiếp tục chờ sửa tay. Còn thiếu chạy lại toàn volume và fault injection native cho crash giữa save, mất heartbeat và cleanup job. |
| Strict Provider Replay | BLOCKED. Thiếu phản hồi gốc tương ứng với request của draft, Integrated Review và Vision. Stage-boundary replay dùng kết quả dịch đã lưu. |
| Chất lượng clean P5 | 182 còn vệt sáng cần editor đánh giá. 027/B004 có geometry clipping và chưa quy được bước tạo quầng. Các guard ảnh vẫn giữ trường hợp thiếu bằng chứng để sửa tay. |
| Min-size và clean proof | 23 vùng không vừa cỡ tối thiểu và 9 vùng bị safety gate từ chối cần editor xác nhận câu, style, geometry hoặc clean thủ công. |
| P4-B và WP8 | Candidate cache chiều rộng đạt mức giảm trung vị 0,33% trên ba cặp warm, dưới ngưỡng 20%, nên vẫn ở sandbox. Preset font riêng theo series và `char_budget` cần đánh giá tác động tới bounds, chất lượng dịch và cache trước khi đổi. |
| P2 Pilot và V4 | Pilot 25 ứng viên và 120 mẫu Phase 1B đang chờ editor. P6 causal memory, P8 reference edition và P9 crop batching còn chờ bằng chứng và điều kiện được duyệt. |
| Nền tảng | Fresh dependency install đã kiểm trên Apple Silicon. Fresh model download, macOS hoàn toàn trắng và Photoshop/Windows native chưa được xác minh. |
| Quyền sử dụng | Quyền thương mại và phân phối lại balloon weight vẫn UNRESOLVED. Metadata nguồn, README model card và metadata ONNX có điều khoản mâu thuẫn. Cần xác nhận theo revision cụ thể và kiểm các model, font, dependency theo phạm vi phát hành. |

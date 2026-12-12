# Translation V4 · Phase 1B

Ngày 10/12/2026 · baseline `main@52ff22c` · trạng thái **đã xuất gói development, chờ editor chấm 120 bóng**. Phiên này chỉ đọc bản dịch lưu. Mẫu không có reference nghĩa do người thật duyệt.

## Gói chấm mù

Giao riêng thư mục editor (`work/translation_v4_phase1b_dev/editor/`) cho người chấm. [Hướng dẫn và lệnh tổng hợp](../../tools/phase1b/README.md) · [schema phiếu](../../tools/phase1b/schema.json) · [audit cast](TRANSLATION_V4_CAST_AUDIT.md).

| Tầng chính, mỗi bóng thuộc đúng một tầng | Bóng |
|---|---:|
| Review hoàn thành và đổi câu | 40 |
| Hai bản trùng, có sửa tay Photoshop khớp nhật ký | 40 |
| Biên nhóm theo vị trí trong Test Plan | 20 |
| Cờ vai, tham chiếu hoặc đổi xưng hô | 20 |

Vol 31/32/33 lần lượt có 38/40/42 bóng. Toàn mẫu có 59 cặp khác, 61 cặp trùng và 57 bóng gắn cờ OCR. Trạng thái Review gồm 93 completed và 27 failed. Việc lấy nhiều ca có cờ, ca failed và ca sửa lịch sử là chủ đích thiết kế. Tổng hợp giữ riêng trạng thái và có bảng theo volume/tầng. Vol 35 chỉ đóng góp telemetry. Seed 20261210. ID pilot đã loại cả khi editor chưa chấm. Chặn 15 trang held-out từ bước lấy mẫu đến ảnh và thoại lân cận, giữ riêng 29/25/62 bóng của ba volume.

Mỗi bóng có crop nguyên cỡ, ảnh trang và tối đa hai thoại trước/sau. 120 crop và 155 ảnh trang độc lập. Lượt sửa đầu chia theo nhóm, 60 bóng mỗi arm. Sau khi editor khóa bản sửa, công cụ mới hiện cả A/B để so và gắn nhãn. Chưa có phiếu editor, vì vậy độ chính xác, Helped/Hurt/Neutral, độ tự nhiên, lỗi vai/xưng hô/thuật ngữ, lỗi biên và phút sửa nghĩa/100 bóng đều đang chờ đo.

## Telemetry lưu trên đĩa

Đếm các attempt của run V4 và các kết quả cuối nhóm. Input/output là prompt/completion token do provider báo. Tổng usage trên attempt đã gồm hai pass. Thời gian làm tròn đến giây.

| Vol | Nhóm / bóng | Nhóm IR failed / bóng affected | Input Draft / IR | Output Draft / IR | Giây Draft / IR |
|---|---:|---:|---:|---:|---:|
| 31 | 88 / 969 | 3 / 18 | 1.790.109 / 1.809.845 | 264.609 / 225.425 | 5.051 / 4.572 |
| 32 | 87 / 866 | 2 / 19 | 1.777.833 / 1.739.187 | 246.001 / 198.240 | 4.165 / 3.708 |
| 33 | 90 / 904 | 8 / 109 | 1.717.334 / 1.601.913 | 106.544 / 94.066 | 3.807 / 4.433 |
| 35 | 10 / 130 | 0 / 0 | 215.443 / 228.250 | 10.990 / 9.589 | 223 / 206 |

Script xuất cả số quan sát cho token detail và thời gian. Một số retry và usage không được provider ghi đầy đủ. Cần hóa đơn hoặc giá áp dụng đúng hợp đồng để tính USD lịch sử. Phút lettering cần phiên Photoshop thật. Hiệu ứng nhân quả của ledger và khả năng cải thiện chất lượng toàn volume vẫn cần đối chiếu bằng chứng ngoài số đếm. Không có căn cứ từ gói chưa chấm để quyết định Adaptive Review.

## Phạm vi kiểm chứng

SHA-256 trước/sau trùng cho năm project production Vol 31–35, ba project sandbox P2 và pilot_batch_25.json. Hash blob của prompts.py và qa.py khớp bàn giao. Trạng thái git lúc kiểm tra là main đi trước origin/main 19 commit, ref main trực tiếp của remote là `7bac0904`. Không stage, commit hoặc push trong mốc này.

Kiểm định đã đối chiếu 120 ID với tập nguồn, tái chọn từ seed, đối chiếu ánh xạ arm, nhóm crossover, từng crop và toàn bộ ảnh ngữ cảnh. Bộ hồi quy hiện hành đạt 598/598 Python và 34/34 bộ JS. Tệp dữ liệu lớn nằm dưới work/ của workspace. Khi chuyển máy cần mang theo cả thư mục editor và lưu riêng khóa phân tích.

Smoke test Edge headless dùng hồ sơ tạm trên gói file local đã kiểm tra bàn phím, zoom, resume, khóa bản sửa trước khi mở A/B, thêm/xóa ô lỗi và thuật ngữ, export và restore. Phiên thử có 0 phiếu xác nhận và trang phát 0 HTTP request. Cờ vai dùng cho precision/recall là cờ lưu trên kết quả cuối, không có snapshot độc lập chứng minh cờ đã có trước review. Truyền lỗi từ ledger cần editor ghi nhận và đối chiếu provenance của nhóm trước. Script xuất chênh lệch trên mẫu đã chấm, không nội suy ROI toàn volume từ 120 bóng này.

# Chấm mù Translation V4 · Phase 1B

## Phiên làm việc của editor

Mở `work/translation_v4_phase1b_dev/editor/index.html` bằng Edge trên máy. Có thể sao chép nguyên thư mục `editor/` sang máy chấm khác. Chỉ người phân tích giữ `key.json` ở thư mục cha. Gói hoạt động offline khi mở trực tiếp bằng trình duyệt, không cần Photoshop hoặc máy chủ.

1. Bấm **Bắt đầu** để xem ảnh nguồn, crop và một phương án. Đọc JP và thoại trước/sau. Bấm vào ảnh để xem đủ độ phân giải. Đồng hồ tạm dừng khi tab bị ẩn, hãy bấm tiếp tục khi quay lại.
2. Sửa bản tiếng Việt ngay trong ô văn bản, hoặc giữ nguyên nếu đã đúng. **Chốt bản sửa** sẽ khóa câu này rồi mở A và B. Lượt sửa đầu đã được chia đều theo nhóm dịch (60 Draft, 60 Review).
3. Ghi lỗi riêng từng phương án, gồm loại, mức độ và nguyên nhân. Ghi tên người nói/nghe hoặc “chưa rõ”, cho biết có cần ảnh để suy vai. Dùng chính sách tập đang đọc để đối chiếu. Ghi mỗi lượt thuật ngữ kể cả khi dịch đúng, dùng cùng tên JP cho cùng khái niệm. Phân biệt trôi thuật ngữ với biến thể hợp ngữ cảnh. Ghi chú bằng chứng nếu nghi lỗi truyền từ bản nháp trước.
4. Chọn A, B hoặc **Ngang nhau** theo chất lượng chung rồi xác nhận phiếu. Chỉ phiếu xác nhận đi vào thống kê. Bản sửa cuối là tham chiếu editor cục bộ, công cụ không đồng bộ về project hoặc P2.
5. Dùng **Alt + ← / →** để chuyển bóng, **Alt + Space** để chạy hoặc tạm dừng, **Tab** để di chuyển trong biểu mẫu. Nút **Xuất tiến độ JSON** lưu cả phiếu đang làm. Mở lại đúng tệp bằng cùng trình duyệt, cùng hồ sơ để tiếp tục. Khi đổi máy, đổi đường dẫn hoặc trước khi xóa dữ liệu trình duyệt, xuất JSON rồi dùng **Khôi phục**. Dùng một tab chấm cho mỗi bản tiến độ.

Đồng hồ tách thời gian sửa nghĩa trước khi mở A/B và thời gian chấm đối chiếu sau đó. Ảnh phóng to mở ngay trong trang chấm và đồng hồ tiếp tục chạy. Nhấn Esc để quay lại phiếu. Khoảng không có tương tác trên 300 giây bị loại toàn bộ và được đếm. Dùng tạm dừng cho cả những lần nghỉ ngắn. Không có phiên lettering trong HTML.

## Tái xuất và giải mã

Chạy từ thư mục gốc bằng Python trong môi trường hiện có (Pillow dùng để xuất ảnh).

```sh
.venv/bin/python tools/phase1b/export.py --chef "/path/to/authorized/source" --seed 20261210 --output work/phase1b_reproduction
.venv/bin/python tools/phase1b/summarize.py work/translation_v4_phase1b_dev
.venv/bin/python tools/phase1b/summarize.py work/translation_v4_phase1b_dev ~/Downloads/phase1b-progress.json
```

Lệnh đầu yêu cầu một thư mục đích mới. Lệnh thứ hai đọc telemetry và cho trạng thái chưa chấm. Lệnh cuối in JSON kết quả ra stdout. Chỉ giải mã sau khi kết thúc phiên chấm. Giữ bản sao tiến độ gốc để đối chiếu.

## Chọn mẫu và đọc kết quả

- Các tầng độc quyền lần lượt rút 20 ca có cờ nhân vật/xưng hô, 20 ca ở vị trí 0, 1, 18, 19, 40 ca hai bản trùng và có sửa Photoshop đã khớp nhật ký, 40 ca review hoàn thành đã sửa. Chỉ lấy một lần mỗi ID. Lịch sử sửa lấy từ job và result khớp ID, manifest, trang và văn bản ở ba đợt image_compare. Đây là tập con có bằng chứng sửa thực tế.
- Trong từng tầng, xáo theo seed rồi rút luân phiên theo volume, trạng thái review và cờ OCR. Cờ rủi ro là đại diện cho độ khó trước khi có nhãn thật. Vị trí ranh giới theo index trong nhóm của run lưu. Hai câu nguồn liền trước và sau theo thứ tự đọc có ảnh trang đi kèm. Ngữ cảnh dừng ở biên held-out hoặc ID pilot. Đối chiếu SHA-256 ảnh trước khi xuất.
- `schema.json` mô tả tệp tiến độ phiên bản 1. `stage=edit/compare/done` lần lượt là đang sửa, đang đối chiếu, đã xác nhận. Thời gian là mili giây. Mỗi lỗi có một trục chính để tính điểm một lần. `winner` luôn là lựa chọn mù. JSON công khai chỉ mang ID bóng ẩn danh. Khóa riêng lưu seed, SHA project, hoán vị, nhóm, trang, cờ và telemetry. Không đưa khóa lên màn hình editor.
- `by_review_status` tính Helped/Hurt/Neutral trên các cặp khác nhau đã xác nhận. `errors_by_status_and_arm` đếm lỗi theo nguyên nhân, severity, trục, điểm phạt/100, cờ vai, thuật ngữ, khoảng cách chỉnh sửa và ranh giới. `effort_by_status_and_arm` chỉ tính thời gian sửa nghĩa trên phương án được xem đầu tiên. Review overhead đo thời gian chấm cả cặp, nhóm theo bản sửa đầu. `volume_stratum_status` cho số phiếu và tác động theo tầng. Không dùng tỷ lệ mẫu có chủ đích để ước lượng chất lượng toàn volume.
- `archive_by_volume` dùng mọi attempt đã lưu, đếm trạng thái cuối theo nhóm, tách Vol 35. Với ba bộ đếm token chính, attempt.usage đã gồm review, nên trừ review trước khi quy cho draft. Các trường details chỉ lấy từ pass tương ứng theo combined_usage. Số quan sát có mặt đi kèm từng loại token, thời gian và latency. p95 dùng nearest rank. Số attempt và retry quan sát được có thể thấp hơn số request provider thực xử lý. Usage thiếu, chi phí Vision/Address độc lập và giá USD không thể suy ra từ các attempt này. Đánh giá ROI cần lưu ý đơn vị chi phí toàn nhóm và việc lấy mẫu phi tỷ lệ.

Kiểm tra sampler độc lập từ root bằng `.venv/bin/python -m unittest tools.phase1b.test_sampling`. Bài test chỉ dùng metadata sinh trong bộ nhớ.

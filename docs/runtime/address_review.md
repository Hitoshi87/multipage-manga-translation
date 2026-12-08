# Rà xưng hô cho vol đã dịch bằng API

Mở lại `Photoshop_Typeset.jsx`. Trong tab **Tự động**, chọn **Rà xưng hô vol đã dịch (API)**,
rồi chọn `project_*.json` trong thư mục kết quả. Không chọn `draft_*.json`.

Chức năng đọc câu Nhật và bản dịch hiện tại trong project, không OCR/quét lại PDF. Nếu đã sửa
lời thoại trực tiếp trong Photoshop sau khi xuất, cần nhập các câu sửa về project trước;
phiên bản này chưa tự đọc các sửa tay trong layer PDF/PSD.

1. Kiểm tra host/model, nhập quy tắc theo chiều người nói → người nghe, tên riêng và bối cảnh
   đã xác nhận. Các quy tắc này dành riêng cho lượt rà, không sửa profile của lượt dịch cũ.
2. Mặc định 40 câu/nhóm, tối đa 4 trang có câu đích, kèm tối đa 12 câu trước và 12 câu sau.
   Nhóm tự giảm theo giới hạn ký tự đầu vào. `off` không gửi ảnh và tiết kiệm token;
   `page` gửi ảnh nguồn của các trang đích, cần model hỗ trợ ảnh. Đây là lựa chọn cho toàn
   lượt rà; chưa có cơ chế tự gọi vision riêng cho những câu mơ hồ.
3. Bấm **Tạo lượt rà**: chỉ chuẩn bị và báo số nhóm, chưa gọi API. Bấm **Chạy / tiếp tục API**
   mới phát sinh phí ở API đang cấu hình. API key dùng biến môi trường/file key của tool.
   Tạo lượt mới lưu bản lượt trước sang file lịch sử; tiếp tục luôn dùng cấu hình đã lưu.
4. Có thể bấm **Dừng**; request đang chạy được lưu trước khi dừng. Mỗi nhóm chỉ gọi một request,
   không tự retry khi lỗi. Bấm tiếp tục để thử lại nhóm lỗi; request lỗi vẫn có thể bị provider
   tính phí. Nhóm đã hoàn thành không gọi lại. Số token hiển thị theo số liệu provider trả về;
   đây không phải dự toán giá và chưa có hạn mức chi phí tự dừng.
5. Xem câu Nhật, câu cũ, đề xuất, lý do và độ chắc chắn. **Chọn câu sửa** chỉ chấp nhận câu
   đang chọn; **Bỏ qua** loại đề xuất đó. Mục chưa đủ căn cứ có `vi=null`, chỉ để kiểm tra,
   không thể chấp nhận thành câu mới. Mức chắc chắn do model tự đánh giá, không phải bảo đảm.
   **Chọn toàn bộ đề xuất** chấp nhận tất cả câu thay thế cụ thể đang pending, kể cả medium/low;
   không chọn lại những câu đã bỏ qua và không chọn mục `vi=null`.
6. **Xuất bản sửa** tạo thư mục `address_fixed_<id>` chứa `project.json`,
   `address_changes.json` và `changed_pages.json` cho các trang có câu được chọn.
   Bản dịch gốc, PDF và PSD hiện tại được giữ nguyên. Mở project mới qua **Dịch AI / project**
   để dùng bản sửa trong luồng typeset hiện có; vẫn phải kiểm tra và xuất lại trang.
   Mapping bao gồm các câu còn lại của trang dưới dạng nháp, không tự duyệt các câu đó.
7. **Áp dụng vào PDF/PSD bản sao**: chọn thư mục xuất gốc có `draft_*.json`/`batch_*.json`.
   Tool đối chiếu đúng manifest, tìm layer bằng mã bóng thoại và chỉ cập nhật câu đã chọn.
   PDF phải giữ layer; bản flatten không thể sửa bằng bước này. Kết quả ở `PDF_SUA_XUNG_HO`
   cạnh project mới, kèm `repair_log.json` và checkpoint. Các trang không có sửa không được
   xuất lại. Câu hiện tại khác câu đã rà được giữ nguyên và báo cần xem lại. Các câu đã đúng
   sẵn được bỏ qua. Font/style được giữ; câu sửa được cân lại trong bóng thoại. Nếu phép đổi
   tên giữ style gốc cần co chữ, giới hạn co tối đa 20% và phải nằm trong hình bóng thoại.
   Câu không đặt vừa được giữ lại để duyệt, không ép đè lên artwork.

Có thể chạy lại bằng **File → Scripts → Browse → Photoshop_ApplyAddressReview.jsx**,
chọn `apply_address_job.json` trong thư mục project mới. Script tiếp tục từ log, không gọi API.

Lượt rà được checkpoint cạnh project dưới tên `*.address_review.json`. Các file này chứa
nội dung truyện và quy tắc, không chứa giá trị API key. Không đưa vào Git.

Nếu nguồn, bản dịch, trạng thái duyệt hoặc ngữ cảnh trong project thay đổi sau khi tạo lượt rà,
tool từ chối gọi tiếp/xuất kết quả cũ và yêu cầu tạo lượt mới. Câu sửa đã chấp nhận có lịch sử;
bản rút gọn cũ của câu đó bị vô hiệu để tránh chèn lại lời thoại cũ.

Phạm vi rà là xưng hô, tên và vai trò trong hội thoại, không dịch lại toàn tập. Không ép mọi
nhân vật cùng đại từ, không mặc định `ママ` là mẹ. Model vẫn có thể nhận nhầm người nói;
chế độ không ảnh chỉ báo các quan hệ chưa rõ, không thể bảo đảm nhận diện nhân vật.
Phiên bản này dùng ngữ cảnh lân cận và quy tắc người dùng; chưa xây sổ quan hệ nhân vật tự
động theo cả chương và chưa tự đồng bộ các sửa tay từ Photoshop về project.

## RPC

Các operation `translation_address_prepare`, `translation_address_status`,
`translation_address_step`, `translation_address_decide`, `translation_address_export`
được gọi qua bridge hiện có, dùng JSON và Python đa nền tảng. `prepare` nhận `project`,
`run_id`, tùy chọn `profile`, `rules` (`general_prompt`, `glossary`, `address_policy`),
`group_size`. `step` tối đa một request tính phí; `decide` nhận `segment_id`, `decision`
(`accepted`, `rejected`, `pending`). `export` chỉ xuất các câu đã chấp nhận.
`translation_address_decide_many` nhận `segment_ids` và quyết định, kiểm tra toàn bộ trước
khi ghi một checkpoint. `translation_address_pdf_job` nhận project đã xuất và `source_folder`,
chuẩn bị job cho Photoshop; bước chuẩn bị không sửa PDF và không gọi API.

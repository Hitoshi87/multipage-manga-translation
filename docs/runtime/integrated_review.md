# Lưu Nhật–Việt và kiểm tra tích hợp khi dịch

Lượt dịch mới (quality version 4) mở rộng lượt `dialogue_review` hiện có sang kiểm tra nghĩa,
thiếu/thêm ý, độ tự nhiên, thuật ngữ và xưng hô. Khi bật kiểm tra, mỗi nhóm vẫn có hai request:
dịch nháp rồi biên tập. Không thêm một lượt rà toàn vol mặc định. Tắt checkbox kiểm tra sẽ
chỉ dịch một lượt. Các lượt cũ giữ phạm vi kiểm tra cũ để không đổi cấu hình giữa chừng.

Với project mới trong tab Tự động, nhóm mặc định tăng từ 7 lên 20 câu, ngữ cảnh trước từ 6
lên 12 câu, tối đa 4 trang đích/nhóm. Nhóm tự giảm theo giới hạn ký tự. Project cũ giữ cỡ
nhóm/ngữ cảnh đã lưu. Nhóm được chia theo trang và giới hạn đầu vào, chưa tự phân cảnh hay
nhận diện nhân vật đáng tin cậy. Chế độ Nhanh vẫn không gửi ảnh; Chất lượng gửi ảnh cả trang
như hai lần thử 12/16 trang. Project mới mặc định tối đa 8192 token đầu ra, timeout 90 giây
cho mỗi request và không retry ở tầng HTTP. Project cũ giữ các giá trị đã lưu. Timeout socket
không phải bảo đảm tổng thời gian request luôn dưới 90 giây.

Chọn đúng bộ quy tắc dịch ở dropdown cạnh nút rà xưng hô trong tab Tự động. Có thể chọn
The Chef ngay cả khi style chữ mang tên khác. Sau khi lưu Văn phong / xưng hô, quy tắc vừa
lưu được chọn tự động. Cấu hình đã
lưu của lượt cũ không tự nhận quy tắc mới; cần tạo lượt mới trong project riêng nếu muốn thử.

Mỗi nhóm hoàn thành lưu tại `<tên-project>.bilingual/<run-id>/<group-id>.json` và `.html`:

- Trang, mã bóng, tọa độ và đường dẫn ảnh Nhật gốc.
- OCR nguyên bản, câu Nhật dùng để dịch, revision và trạng thái nguồn.
- Việt nháp trước lượt kiểm tra, Việt sau kiểm tra, các cảnh báo.

HTML có thể mở bằng trình duyệt để đối chiếu. Đây là snapshot lúc dịch, không ghi đè khi sửa
tay về sau. `draft_translation` cũng được giữ ngay trong project. Khi không ghi được file
đối chiếu riêng, kết quả API vẫn được lưu trong project và có cảnh báo backup. Các file này
chứa nội dung truyện, được loại khỏi Git. Lưu dữ liệu không gọi thêm API.

Trong tab Tự động, bấm **Nhật–Việt đã lưu**, chọn project để mở danh sách các nhóm đã lưu.
Nút này không gọi API. Nếu HTML bị mất nhưng JSON còn, tool tạo lại phần xem từ JSON;
không thay nội dung snapshot đã lưu. Các lượt chưa có bản lưu báo rõ thay vì tạo dữ liệu giả.

Bản nháp được checkpoint vào `*.draft.json` ngay sau request dịch, trước request biên tập.
Nếu tiến trình bị ngắt giữa hai bước, chạy tiếp có thể dùng lại bản nháp khi prompt, profile,
nguồn, ảnh và ngữ cảnh vẫn khớp, không trả phí dịch lại phần đó.

Kiểm tra lỗi API giữ bản nháp và đánh dấu cần xem lại; không coi đó là đã được biên tập.
Không tự xác nhận người nói, người nghe hay OCR chỉ vì model trả kết quả hợp lệ. Chỉ rút câu
cho typeset sau khi đã có bản dịch đầy đủ. Những sửa tay trong Photoshop chưa tự đồng bộ
về project.

Không thể suy ra thời gian cả vol từ thời gian API của mẫu nhỏ: OCR, clean và xuất Photoshop
là các công đoạn khác. Cần đo riêng các công đoạn đó trước khi kết luận giảm được bao nhiêu
so với 6–8 giờ/vol. Số câu AI thay đổi và số flag không phải thước đo độ chính xác bản dịch.

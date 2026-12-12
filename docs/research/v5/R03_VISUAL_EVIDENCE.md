# R03 — Bằng chứng kiểm tra ảnh

Kiểm tra trực quan ngày 10/12/2026 trên crop native của The Chef Vol 35. Nguồn là snapshot Photoshop, clean là composite source với overlay của replay `art_draft` tại `ca2f667`. Alpha biểu diễn phần overlay được ghi, có thể bao gồm nền quanh chữ và phần của vùng lân cận. So thêm composite `2846331` khi có. Danh sách crop, tọa độ và SHA-256 (`work/r03-terra/regions.json`) · Tổng quan (`work/r03-terra/regions.jpg`)

Mức độ trong bảng dựa trên tác động nhìn thấy tại vùng khảo sát. **Cao** là mất thông tin thoại, **trung bình** là dấu vết có thể thấy trong bản clean hoặc cần xử lý trước khi xuất, **thấp** là dấu nhỏ cần kiểm tra khi dàn chữ.

| Trang · vùng | Quan sát và bằng chứng | Mức độ |
|---|---|---|
| 005 · B006 | Clean để lại các mảng sáng nhạt theo hình hai cột chữ và chuỗi dấu chấm. Alpha phủ rộng hơn nét mực để tạo ngữ cảnh. Viền quanh các mảng có thể thấy trên nền trắng ở ảnh native. Raw (`work/r03-terra/005-B006/source.png`) · Clean (`work/r03-terra/005-B006/after.png`) · Alpha (`work/r03-terra/005-B006/alpha.png`) | Trung bình |
| 021 · B005 | Có các mảng nhạt hình chữ trên nền sau clean và một chấm tối nhỏ gần đầu cột giữa, ở khoảng tọa độ crop (286, 48). Raw có dấu của chữ trong khu vực này. Chưa đủ chứng cứ để phân biệt mực sót và artefact sinh ra. Raw (`work/r03-terra/021-B005/source.png`) · Clean (`work/r03-terra/021-B005/after.png`) · Alpha (`work/r03-terra/021-B005/alpha.png`) | Trung bình |
| 027 · B004 | Clean còn nhiều mảng sáng nhạt theo bố cục các cột chữ. Ký tự cuối phía dưới đã được xóa trong bản mới. Hiệu ứng nền là quan sát bổ sung cho lỗi chữ sót của bản cũ đã ghi trong audit. Raw (`work/r03-terra/027-B004/source.png`) · Trước (`work/r03-terra/027-B004/before.png`) · Sau (`work/r03-terra/027-B004/after.png`) · Alpha (`work/r03-terra/027-B004/alpha.png`) | Trung bình |
| 005 · B006 | Manifest OCR ghi `大 内 さん`, trong khi cột bên trái ảnh gốc còn có `乱暴は……`. Nội dung thoại bị thiếu trong chuỗi nguồn của replay. Raw (`work/r03-terra/005-B006/source.png`) · Manifest (`work/vol35-clean-coverage/final/005/manifest.json`) | Cao |
| 021 · B005 | Manifest ghi `見 ろ ッ だ か ら`, trong khi cột bên trái còn có `ワシは……`. Raw (`work/r03-terra/021-B005/source.png`) · Manifest (`work/vol35-clean-coverage/final/021/manifest.json`) | Cao |
| 027 · B004 | Manifest bắt đầu bằng `なんでも` rồi tới `手配した`. Trên ảnh có thêm hai cụm `今日のために` và `藤原代議士が特別に` ở giữa. Raw (`work/r03-terra/027-B004/source.png`) · Manifest (`work/vol35-clean-coverage/final/027/manifest.json`) | Cao |
| 021 · B003 | Dòng raw có `ハンデとかは つけんのかね!?`. Manifest ghi `ハン デ と か は つっ けん の か ね :`, có thêm ký tự nhỏ và dấu câu sai. Raw (`work/r03-terra/021-B003/source.png`) · Manifest (`work/vol35-clean-coverage/final/021/manifest.json`) | Trung bình |
| 021 · B004 | Raw có `アッ!!`, manifest ghi `アッ リー:`. Vùng đã mang cảnh báo OCR thấp. Raw (`work/r03-terra/021-B004/source.png`) · Manifest (`work/vol35-clean-coverage/final/021/manifest.json`) | Trung bình |

Các mảng nhạt **có hình dạng tương ứng alpha**, gợi ý sai khác độ sáng giữa pixel phục hồi và nền lân cận. Đây là giả thuyết về nguyên nhân, chưa cô lập được do infer, màu giấy hay bước tạo overlay. B006 và B005 thuộc `art_inpaint_ids`. Riêng B004 trang 027 cần truy vết nhánh thực tế trước khi quy lỗi cho flat ink. Alpha lớn hơn nét chữ là quan sát, vùng đệm đó chưa đủ chứng minh mask đã xóa tranh.

Quan sát các crop 005 B006, 021 B003 và B005 cho thấy nét mặt và viền bóng còn liên tục ở phần không bị chữ che. Không có ảnh nền gốc phía dưới chữ để xác minh phần tranh được tái tạo. Chưa xác nhận được nét tranh bị xóa, viền tile hoặc vùng làm mờ độc lập trong bộ này. Các vùng 008 B001, 021 B006 và 026 B001 được giữ nguyên để clean tay. Các lỗi chữ sót ở 006 B007/B010 và 027 B004 thuộc bản `2846331` đã được sửa trong replay sau theo ảnh đối chứng và audit. Audit cũ (`work/vol35-clean-coverage/AUDIT.md`)

## So với Lilybeta trên cùng ảnh

Ảnh đối thủ hiện có là phép thử screentone với cùng lỗ nhân tạo và cùng nguồn, không phải kết quả clean toàn trang. Trong mẫu **hidden_line** tổng hợp, cả MMT và Lilybeta chấp nhận phục hồi lưới và làm mất nét đen nằm hoàn toàn trong lỗ. Đây là lỗi quan sát trên fixture, không phải bằng chứng mất nét ở một trang The Chef. Với sáu crop Vol 35, cả hai đều từ chối nên ô đen còn nguyên là mask thử nghiệm, không phải output clean. Chưa có cặp redraw ngoài đã căn cùng ảnh nguồn để so. Bảng ảnh cùng nguồn (`work/r03-terra/tone-controls.png`) · Kết quả và tọa độ (`work/r03-terra/tone-results.json`)

Không thấy bằng chứng trực quan đủ để kết luận lệch phase trên crop The Chef, hoặc so chất lượng redraw thực tế giữa hai sản phẩm. Kết quả OCR trong bảng là chuỗi manifest của replay, chưa xác minh là nội dung cuối trong project dịch hay PDF. Cần đối chiếu revision và bản được editor xác nhận trước khi sửa dữ liệu.

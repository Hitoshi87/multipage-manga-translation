# RH3 · Điều tra lỗi Photoshop PDF native

**Vol 27, `086.jpeg` tái lập Save a Copy `(-1)` trên Photoshop 26.11.7.** Kiểm trên bản sao, giữ `preserveEditing=true` và `layers=true`. Gate vẫn để pending nếu cả lần đầu và retry thất bại. Bằng chứng từng lần thử (`work/rh3_diagnostics_14be67a/observations.json`)

## Fixture và điều kiện lưu

| Điều kiện | Quan sát |
|---|---|
| Nguồn | JPEG grayscale 8-bit, 3000×4320 px, 300 DPI. SHA-256 JPEG `4493f3667b7e44f0ec2a2646aac93d36b21a131d0ed2ff930093eab5737b9f82`. SHA-256 snapshot `64a1560700f6d3b7ccaee03a924c3101dbe849f782eb2c051f4aa7cd0a2e12ec`. Manifest SHA-256 `548cd9a7da97302da48cf5e1a667d52dc6280e827de410b8bf9d8aff522bc8ce`. |
| Document trước save | Bản sao Photoshop ở grayscale 8-bit, 300 DPI, 3000×4320. Có **13 art layers gồm 6 ArtLayer dạng text**, 2 layer groups, 0 layer ẩn, 26 history states và 2 document mở gồm nguồn và bản sao. Bản sao mang `saved=false` trước save. API không trả tên profile cho nguồn grayscale này. |
| Engine và vùng | `art_draft` áp dụng đủ B001–B006. B002/B003 đi qua art inpaint. Cả sáu vùng đã đặt layer. Lỗi xảy ra sau bước dàn chữ, trước khi sidecar được ghi. |
| Cài đặt | Photoshop PDF giữ native layers, JPEGHIGH chất lượng 10, thumbnail tắt, embed color profile được bật trong options. |
| Đích và quyền | Thư mục sandbox mode `0755`, file đích chưa tồn tại. Đích dài 146/152 ký tự hoặc 100 ký tự, và temp retry 80 ký tự. Vol đích khoảng 103 GiB trống, volume chứa temp khoảng 27–28 GiB trống tại các snapshot đo. Đối chứng `002.jpeg` grayscale 300 DPI lưu PDF editable thành công ở đích 155 ký tự. |
| Temp và scratch | `lsof` thấy Adobe Photoshop Temp trên volume hệ thống. Retry dùng temp cùng volume hệ thống, sau đó mới copy nếu save thành công. Ở ca 086, lỗi xuất hiện ngay trong save ở cả hai đích. Những lần thử này không tới copy/sidecar. Scratch file đang mở không cho biết giới hạn hay space tại từng lệnh nội bộ của Photoshop. |

Fixture và runner (`work/rh3_diagnostics_14be67a/preflight.json`) · Script tạo harness (`work/rh3_diagnostics_14be67a/generate.py`) · Trace (`work/rh3_diagnostics_14be67a/p1.jsonl`)

## Đối chiếu với Vol 34

Trang `115.jpg` ở Vol 34 cũng có đầu vào grayscale 3000×4320, mapping lưu cho ba vùng và lỗi Save a Copy `(-1)`. Checkpoint lịch sử không có snapshot cây layer, bộ setting PDF, magic/sidecar đầu ra sau lỗi hay trace từng lần retry. Lỗi giống mã ở bước save. Chuỗi sự kiện và nguyên nhân bên trong có thể khác. Vol 34 được đọc từ evidence lịch sử. [Báo cáo preflight](RH3_IMPLEMENTATION_REPORT.md)

Các lần lặp với đường dẫn dài và ngắn đều lỗi. Đối chứng thành công với đường dẫn dài hơn và còn đủ dung lượng theo mẫu đo làm yếu giả thuyết chỉ do path length hoặc dung lượng đĩa trống. Các phép thử chưa loại trừ lỗi nội bộ của Photoshop, layer effects, tài liệu cụ thể, hoặc điều kiện scratch tại lệnh save.

## Đối chứng hiệu ứng chữ

Bốn lần dựng chuẩn trong sandbox tái lập mã `-1`, mỗi lần gồm một save trực tiếp và một retry temp. Sau đó chạy thêm một bản sao của 086. Giữ nguồn, mapping, clean overlay, sáu text layer, PDF editable và set save. Harness chỉ bỏ hai lời gọi thêm viền trắng của đường art inpaint cho B002/B003. PDF lưu ngay lần đầu, có sidecar sáu vùng, mở lại bằng Photoshop và qua xác minh sáu layer chữ editable. Không thay đổi production code. Artifact đối chứng giữ riêng trong sandbox.

Kết quả là bằng chứng thực nghiệm về liên quan của **đường áp hiệu ứng art-inpaint trên fixture 086**. Còn thiếu phép tách từng effect, kiểm cây native trước/sau và xác nhận độc lập trên 115 Vol 34. Phạm vi sửa nhỏ nhất có thể thử sau review là cô lập cách tạo hiệu ứng viền của vùng art inpaint và xác minh editability/visibility/contrast trên một tập nhỏ. Không bỏ viền hàng loạt và không chuyển sang PDF phẳng để tránh lỗi. Quan sát đối chứng và native output (`work/rh3_diagnostics_14be67a/observations.json`)

### Tái lập giới hạn ở fixture 086

Tạo thư mục work chẩn đoán mới và copy ba script `prepare.py`, `generate.py`, `run_native.py` từ sandbox đã giao. Từ root repo chạy `prepare.py` để sao chép fixture. Trong config bản thử, chọn các case `086-baseline-probe`, `086-short-probe` và `086-art-stroke-probe`, giữ nguyên phần settings và engine. Đặt `limit.txt` bằng số case, chạy `generate.py`, rồi `run_native.py` khi phiên Photoshop không có tài liệu mở. Hạ tầng local chỉ chấp nhận operation mapping/verify/clean/checkpoint có trong allowlist. Case stroke tạo PDF đối chứng editable ngay trong sandbox. Kiểm file này cùng sidecar và các dòng save trong `observations.json`. Script chuẩn bị (`work/rh3_diagnostics_14be67a/prepare.py`) · Runner (`work/rh3_diagnostics_14be67a/run_native.py`)

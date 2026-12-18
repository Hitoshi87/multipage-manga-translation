# MMT Desktop

Prototype xuất PSD và Photoshop PDF có Type Layer trên macOS. App mở project MMT đã index, dùng lượt dịch đã lưu và gọi Photoshop desktop.

## Chạy từ mã nguồn

Cần bộ cài MMT với môi trường `.venv`, Photoshop, Rust, Node.js và Xcode Command Line Tools. Mở Terminal tại thư mục này và chạy hai lệnh sau.

```sh
npm ci
npm run tauri dev
```

App mặc định tìm runtime ở repo chứa nó. Dùng biến môi trường `MMT_ROOT` khi runtime MMT nằm ở thư mục khác. Đích xuất là thư mục chứa project JSON. Chọn bản sao project để thử riêng các cấu hình khác nhau.

Dán đường dẫn project, chọn lượt dịch và các trang. Với project cũ chưa lưu đường dẫn từng ảnh nguồn, điền thư mục chứa JPEG. Dùng cấu hình render đã lưu của đợt xuất tương ứng nếu cần lặp lại font, clean, cỡ chữ hoặc màu. Chọn **Kiểm tra** để xác minh đích, rồi **Bắt đầu xuất**. **Dừng** đặt yêu cầu hủy. **Tiếp tục** đọc lại biên nhận trước khi xuất từng trang, kể cả sau khi mở lại app.

## Hợp đồng xuất phiên bản 1

Dùng worker JSON hiện có. Các lệnh xuất từ app luôn gửi `editable_only: true`. Render cần `version: 1`, danh sách định dạng, tùy chọn giữ layer, engine, typography, chế độ màu và trạng thái clean thủ công.

| Operation | Trường riêng ngoài `project`, `render` và `editable_only` | Kết quả |
|---|---|---|
| `translation_output_preflight` | `page_ids` | Tên cần phục hồi, lỗi đường dẫn hoặc xung đột tên |
| `translation_output_inspect` | `run_id`, `page_id`, `input`, `include_mapping` | `ready` với revision và mapping, `verified` với biên nhận, hoặc `incomplete` / `attention` |
| `translation_output_publish` | `run_id`, `page_id`, `input`, `revision`, `stage`, `native_verified` | Công bố các file đã mở kiểm với xác nhận layer riêng cho từng định dạng |
| `translation_output_checkpoint` | `run_id`, `page_id`, `input`, `revision` | Cập nhật `desktop_<run>.json` từ biên nhận đã xác minh |

Cả ScriptUI và `scripts/desktop_export.jsx` dùng renderer `scripts/chapter_export.jsxinc`. App gọi Python qua giao thức JSON và khởi động bộ điều phối xuất trên macOS. Bộ điều phối dùng chung khóa Photoshop với supervisor. Publisher vẫn là nơi kiểm hash, revision và biên nhận. File đã sửa bên ngoài sẽ được báo cần đối soát.

## Di chuyển một project xuất

Gọi `translation_output_bind` với `project` và `root` trên bản sao khi tất cả manifest, snapshot và nguồn đã gắn nằm dưới `root`. Worker kiểm hash nguồn và ảnh snapshot, rồi ghi đường dẫn tương đối với file project. Dời nguyên thư mục `root` cùng cấu trúc bên trong. Project kiểu cũ vẫn dùng binding tuyệt đối nếu chưa chạy thao tác này. Đường dẫn tới Series Memory thuộc cấu hình riêng của bộ truyện.

# RH3 · Stage-boundary Replay Coverage

**Kiểm kê chỉ đọc.** Dữ liệu thực từ project/manifest/checkpoint có thể làm đầu vào cho clean và xuất native. Bảng báo mức đủ điều kiện theo metadata, source revision và nội dung mapping đã lưu. Lần chạy tương lai vẫn phải xác minh SHA với bản sao, font, engine, schema và phạm vi sử dụng model. Đếm file PDF/sidecar lịch sử dùng để tìm đối chứng. Chi tiết từng trang (`work/rh3_output_integrity_899a184/stage-boundary-coverage.json`)

| Vol | Trang index / trong phạm vi | Ảnh nguồn duy nhất / manifest và PNG có digest | Vùng có draft và semantic hợp lệ / cần | Trang ứng viên clean→export | Checkpoint / PDF / cặp PDF-sidecar |
|---|---:|---:|---:|---:|---:|
| 26, project V4 chính | 195 / 195 | 195 / 195 | 896 / 1.135 | 158 | 195 / 191 / 188 |
| 27 | 187 / 187 | 187 / 187 | 967 / 967 | **187** | 187 / 186 / 185 |
| 28 | 190 / 190 | 190 / 190 | 1.083 / 1.083 | 190 | 190 / 186 / 186 |
| 29 | 193 / 193 | 193 / 193 | 1.049 / 1.049 | 193 | 193 / 188 / 185 |
| 30 | 182 / 182 | 182 / 182 | 985 / 985 | 182 | 182 / 180 / 177 |
| 31 | 183 / 180 | 180 / 180 | 924 / 940 | 177 | 180 / 177 / 176 |
| 32 | 181 / 176 | 176 / 176 | 799 / 841 | 168 | 176 / 174 / 173 |
| 33 | 181 / 174 | 174 / 174 | 766 / 842 | 162 | 174 / 174 / 174 |
| 34 | 181 / 181 | 181 / 181 | 826 / 877 | **173** | 181 / 180 / 180 |
| 35 | 30 / 30 | 30 / 30 | 130 / 142 | 28 trong 30 index, trên tổng 183 ảnh | 28 / 27 / 27 |

**Cách đếm.** Với mỗi page ID, ghép tên ảnh duy nhất dưới volume, kiểm tập ID trong manifest, sự tồn tại của PNG và digest lưu. Đếm segment không excluded. Một vùng đủ dữ liệu khi có result hoàn tất, draft và semantic hữu hiệu, đúng source version theo `same_source`; nhóm cũng cần context khớp. Loại các trang held-out và cả nhóm có target/context từ trang held-out trước khi nhận result. Vì vậy vùng ngoài held-out có thể thiếu dữ liệu ở Vol 31–33. Số trang ứng viên bao gồm trang 0 vùng cần xử lý, cần chốt pass-through/skip từ manifest đầu vào trước khi chạy. Với Vol 34, SHA PNG đã đối chiếu đủ 181/181 từ RH3-A, các volume khác bảng chỉ kiểm digest hiện diện. Cột PDF ghép theo checkpoint nếu có đường dẫn, hoặc basename, rồi kiểm file nằm trong thư mục output của project. Quy tắc này có thể cho số nhỏ hơn tổng file đếm trong thư mục lịch sử. Script kiểm kê (`work/rh3_output_integrity_899a184/inventory_boundaries.py`)

| Điểm vào | Dữ liệu thực khả dụng | Ranh giới nghiệm thu |
|---|---|---|
| Detection và OCR vào stage tiếp theo | Manifest, `original.png`, ID vùng, hình học, OCR hiệu lực và revision. | Đối chiếu ảnh nguồn, khóa đường dẫn về sandbox, kiểm source/manifest lại trước khi clean. Replay snapshot không đo được accuracy hoặc latency của detection/OCR mới. |
| Translation vào clean/typeset | `draft_translation`, `semantic_translation`, flags, trạng thái và mapping hợp lệ. | Dùng output đã lưu ở boundary. Ghi coverage theo required ID và lý do từng trang loại. 0 API. Với Vol 34, 104–105 và 115 có thể thử bằng kết quả thật hiện tại. 170–177 chỉ phù hợp kiểm gate từ chối/partial. |
| Clean, typeset và export | Chạy native thật trên bản sao và model local hiện tại. PDF lịch sử dùng đối soát. | Đo clean/layout/save và kiểm chữ editable sau reopen. Ghi rõ trang cần nguồn/asset thủ công và trang miễn hợp lệ. |
| Checkpoint và recovery | Chuyển toàn bộ path cần thiết sang sandbox, lưu receipt bản sao, dùng checkpoint sinh từ native run hoặc checkpoint lịch sử đã kiểm. | Tách pause/resume thật, Photoshop/worker mất tiến trình trong sandbox và lỗi synthetic. Đo recovery và đối chiếu manual edits bằng file đã biết provenance. |

Vol 27 là ứng viên đầu tiên cho lượt **toàn volume ở stage boundary** vì đủ 967/967 vùng đã index và toàn bộ 187 trang có nguồn/manifest theo metadata. Xác minh 21 trang 0 vùng, SHA từng ảnh/snapshot và danh sách ảnh kỳ vọng trước khi chạy. Vol 28–30 là lựa chọn dự phòng tương đương về mức coverage metadata. Vol 23–25 có project legacy hoặc V3, chưa được đếm theo contract V4 trong bảng. Vol 22 và 36–41 chưa có project dịch phù hợp trong kiểm kê trước. Sàng lọc lịch sử (`work/rh3_preflight_899a184/alternate-volumes.json`)

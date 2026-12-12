# Kế hoạch nâng cấp dịch và giữ ngữ cảnh MMT

Ngày 12/12/2026 · Mốc đối chiếu `74c91bb` và các thay đổi local trước khi tách app. Mục tiêu là giảm số bóng editor phải sửa vì sai nghĩa, tên và xưng hô trên 100 bóng. Theo dõi riêng chi phí API và thời gian duyệt mỗi chương.

**Mốc hiện tại · QA v7.4 Beta.** Đã triển khai đến đợt 5 và quay lại đợt 1.5. V7.3 bổ sung vai và giới hạn theo cảnh. V7.4 thêm đổi người nghe, tên công ty, tiếng lóng và kiểm phiếu. So với đợt 1, Vol 29 có 4 → 4 và 2 → 2 bóng bị gắn lỗi. Chưa đổi mặc định. [Đối chứng mới nhất và phần cần làm tiếp](../research/README.md)

## Lịch sử triển khai

**Cập nhật 13/12/2026.** QA v7.1 tiếp tục ở Beta. Đợt 2 đã có bộ lọc theo cảnh tùy chọn và đối chứng ngoại tuyến trên 310 bóng. Ngưỡng giảm lỗi 20% dùng khi xét đổi mặc định. Tiếp tục đợt 3 → 4 → 5 trước khi đánh giá lại những lỗi đợt 1 phụ thuộc vào vai và ngữ cảnh. [Cách bật và giới hạn](../runtime/upgrade-status.md)

**Đợt 3 · 13/12/2026.** Đã triển khai gợi ý vai từ ảnh ngoại tuyến, ở Beta. Chỉ 15/128 cặp có đủ hai vai đúng trên mẫu phát triển. Cần kiểm chứng ở cảnh mới, ưu tiên người nghe ngoài khung. Đợt 4 sẽ dùng vai được duyệt làm bằng chứng. [Tiến độ](../../MMT_PROGRESS.md)

**Đợt 4 · 13/12/2026.** Tóm tắt trích câu theo chủ đề và đề xuất từ sửa nghĩa đã chạy ngoại tuyến ở Beta. Sau khi loại 9 nguồn mô phỏng, truy xuất đủ dữ kiện dự kiến ở 5/5 bóng có mục tiêu. Chỉ thêm 1 người nghe đúng trên 171 vùng. Chưa giảm số vùng cần sửa vai. [Cách dùng](../runtime/upgrade-status.md)

**Đợt 5 · 13/12/2026.** Đã xử lý xung đột Ajisawa và Shinjuku của The Chef, xếp hạng theo bóng và chia lượt E5. Đối chứng tắt/Exact/E5 giữ nguyên Series Memory trên 171 bóng, lần lượt gửi 4/8, 8/8 và 8/8 dữ kiện. Mẫu nhóm dài có thêm liên kết thừa. Tiếp tục Beta và giữ Story RAG tắt mặc định. Cần đo trên bản dịch mới có đủ cặp vai độc lập và tình huống chỉ khớp ngữ nghĩa trước khi cân nhắc đổi mặc định.

**Quay lại đợt 1.5 · 13/12/2026.** Đợt 5 giữ Beta. QA v7.2 sửa cục bộ sau Review và giữ chờ duyệt. Kết quả trên 444 bóng đã xem cho 20/47 vị trí có đề xuất khắc phục lỗi cũ, còn 27. Hai mẫu trước khi dùng để chỉnh lần lượt vẫn còn 7/7 và 9/9 vị trí bị đánh dấu. Chưa đủ điều kiện bật mặc định. Không dùng lại Vol 34, 36–41 trong phép nghiệm thu độc lập tiếp theo.

## Điểm xuất phát

- V4 mặc định dùng 6 câu nguồn trước. Bộ nhớ hội thoại xét tối đa 18 mục trong phạm vi 5 trang trước. Series Memory dùng vai đã xác nhận để chọn dữ kiện. Trường vai của bóng trong yêu cầu ban đầu được khởi tạo là `unknown`. Cần kiểm chính xác phần đi tới model ở cả Draft và Review. [Tạo nhóm](../../manga_ai/translation/grouping.py) · [Chọn dữ kiện](../../manga_ai/translation/series_context.py) · [Bộ nhớ hội thoại](../../manga_ai/translation/continuity.py)
- Tên, bí danh, quan hệ có hướng và khoảng hiệu lực đã có trong SQLite v2. Khi đăng ký tập mới, MMT có thể nối nguồn trước đó trong cùng thư mục dự án, SQLite, bộ truyện, ấn bản và timeline. Dữ kiện đề xuất chờ editor duyệt. Story RAG mặc định tắt. [Series Memory](../../manga_ai/translation/series_memory.py) · [Đăng ký tập](../../manga_ai/translation/memory_workbench.py)
- Chấm mù Carbon trên 10 bóng Vol 35 cho cùng số lỗi ở sáu cấu hình trước/sau × tắt/Exact/E5. Sai nghĩa 0/10, tên 1/4, xưng hô 0/7. Sau khi thêm tên chuẩn, phép thử riêng Vol 27 → 35 đúng Ajisawa ở 2/2 bóng. Chưa có bằng chứng E5 cải thiện bản dịch trên mẫu này. Chấm mù (`work/vol35-blind-20261212/Ket qua Vol 35.json`) · Nối tập (`work/vol35-memory-autolink/Ket qua Vol27 den Vol35.json`)

## Thứ tự triển khai

Ước lượng cho một người quen mã nguồn, tính theo ngày công kỹ thuật. Thời gian chờ editor, API và chuẩn bị dữ liệu tính riêng.

| Đợt | Công việc và vị trí sửa | Đầu ra và điều kiện qua đợt | Ngày |
| --- | --- | --- | ---: |
| 0 · Đóng băng đối chứng | Dùng công cụ Phase 1B, lưu phiên bản OCR, model, prompt, profile, nhóm, binding và SQLite trên bản sao. Chốt nhãn người nói, người nghe và dữ kiện cần dùng trước khi xem bản dịch. | Tái tạo được nhóm, nguồn, thứ tự và nội dung từng yêu cầu. Phân biệt lỗi OCR, thiếu dữ kiện, truy xuất sai, bị cắt và model dịch sai. | 1 |
| 1 · Vai đã duyệt, quan hệ và QA nghĩa | Nối vai hợp lệ vào từng bóng trong Draft và Review. Kiểm chiều A→B, B→A, mốc đổi quan hệ, lời trích dẫn, bí danh trùng. Dành chỗ cho tên, xưng hô đã duyệt và kiểm nghĩa. Sửa `service.py`, `series_context.py`, `continuity.py`, `qa.py`. | Kiểm được nội dung thực gửi, lý do bỏ mục và trạng thái Review. Đổi vai hoặc nguồn làm mất hiệu lực bản nháp liên quan. Tất cả ca hồi quy bắt buộc bên dưới qua. | 3–4 |
| 2 · Ngữ cảnh theo cảnh và chi phí | Tận dụng thứ tự đọc, panel và cặp hỏi–đáp. Giảm câu cũ khi đổi cảnh, giữ lời thoại nối trang. Loại mục lặp giữa các nguồn. Dùng chung cách ưu tiên cho Draft và Review. Sửa `grouping.py`, `dialogue.py`, `continuity.py` và Context Inspector. | So với cửa sổ 6 câu. Đếm câu cần thiết bị mất, số lần Review bị bỏ, ký tự, token thực nếu API trả về, thời gian và số lượt gọi. Không tăng số lượt dịch thường lệ. | 2–3 |
| 3 · Gợi ý vai từ hình | Kết hợp OCR, nhãn gọi tên, khung tranh, đuôi bóng và vị trí nhân vật trong pre-scan. Dùng `scene_context.py`, `vision.py` và `scripts/series_memory.jsxinc`. Xử lý riêng lời dẫn, độc thoại, người ngoài khung và nhiều nhân vật. | Giao diện cho xem vùng ảnh, lý do và sửa từng vai. Đo riêng tỷ lệ đúng trên gợi ý, tỷ lệ có gợi ý và số lần editor phải sửa. Gợi ý mơ hồ để trống. | 4–6 |
| 4 · Tóm tắt chương và phản hồi | Từ nguồn đã kiểm, tạo đề xuất sự kiện hoặc tóm tắt có dẫn trang và vùng. Tóm tắt cần ít nhất hai trang cùng chương. Dùng `feedback_importer.py` để lấy quyết định duyệt nghĩa, đề xuất tên hoặc quy tắc xưng hô. Tách riêng chỉnh xuống dòng, cỡ chữ và biên nhận ghi chú. | Duyệt, từ chối, thu hồi và chạy lại không tạo bản trùng. Mọi đề xuất đều có nguồn và revision. Sửa OCR làm vô hiệu bằng chứng cũ. Dữ kiện chờ duyệt không được gửi đi. | 3–4 |
| 5 · Xếp hạng Story RAG và kiểm chứng | Sau khi có vai và dữ kiện đủ tốt, xếp hạng theo từng bóng bằng tên, quan hệ, sự kiện và E5. Đo thiên lệch hiện tại khi chỉ xét tối đa 8 bóng đầu và 24 ứng viên ngữ nghĩa. Thử chia lượt xử lý local trong cùng ngân sách. Sửa `story_retrieval.py` và `series_context.py`. | Chấm mù tắt/Exact/E5. Đo dữ kiện cần thiết được gửi, dữ kiện thừa, số lỗi dịch mới và số lỗi được sửa. Thiếu model hoặc điểm E5 lỗi phải quay về Exact. Giữ tùy chọn thử nghiệm khi chưa thấy lợi ích. | 3–4 |

Tổng dự kiến **16–22 ngày công**. Mốc đầu sau **4–5 ngày** có thể kiểm bằng dữ liệu đã lưu và API giả lập. Đợt 3 và 4 có thể phát triển độc lập sau khi thống nhất định dạng vai và nguồn ở đợt 1.

## Phạm vi thay đổi đầu tiên

1. Ghi test đối chiếu trường vai, tên, dữ kiện và `meaning_checks` ở biên gọi provider. Bao gồm trường hợp thiếu chỗ khi Review thêm bản nháp, bật/tắt Memory và RAG, chạy lại từ cache và nguồn đổi giữa hai lượt.
2. Dùng chung kiểm tra vai đã duyệt, đúng revision và đúng phạm vi. Chỉ chuyển ID cần thiết, không đưa thông tin người duyệt vào prompt. Từng vai có thể để trống. Xưng hô có hướng yêu cầu đủ hai vai. Giữ vai chưa biết khi thiếu bằng chứng.
3. Nếu không đủ chỗ, bỏ ngữ cảnh lặp và ít liên quan trước. Ghi rõ mục bị loại theo bóng. Khi thiếu chỗ cho kiểm tra bắt buộc, đánh dấu cần rà và hiển thị lý do ở báo cáo. Chỉ áp dụng chính sách mới cho lượt bật thử, lưu phiên bản trong chữ ký cache và giữ khả năng mở lại project cũ.
4. Mở rộng QA theo từng nhóm lỗi có đối chứng đúng và sai, bắt đầu với phủ định, chủ thể hành động, thời hạn và suy diễn quan hệ. Ưu tiên cảnh báo có nguồn, để editor quyết định khi câu có nhiều cách hiểu.

## Kiểm chứng trên truyện thật

| Bộ kiểm | Cách dùng |
| --- | --- |
| Hồi quy Vol 27 → 35 | Kiểm nguồn 032/B007, tên Ajisawa ở 006/B001 và 027/B007, trông nom tạm ở 008/B003, đón về ở 016/B004. Thêm đối chứng có nhận con nuôi rõ ràng, đảo vai, đổi ấn bản, đề xuất chưa duyệt, thu hồi, nguồn tương lai và OCR đổi. |
| Phát triển | Dùng 25 ca phản hồi và 120 bóng phát triển theo kế hoạch có sẵn. Bổ sung cảnh mới thực sự cần thông tin từ tập trước và cảnh đối chứng không cần RAG. Loại trùng trang, ngữ cảnh và bằng chứng từng dùng để chỉnh. |
| Chấm mù | A/B từng thay đổi với cùng Carbon, OCR, prompt, thứ tự nhóm và giới hạn đầu vào. Khi thử riêng prompt, chỉ thay prompt. Khi thử RAG giữ Series Memory bật và cùng snapshot. Ẩn nhãn cấu hình, xáo thứ tự, chấm riêng từng tiêu chí có đủ bằng chứng. Ghi số ca đúng→sai, sai→đúng và chưa phân xử. |
| Xác nhận cuối | Giữ riêng 116 bóng trên 15 trang theo kế hoạch Phase 1B. Chỉ mở sau khi chốt cấu hình. Dùng bộ độc lập khác nếu bộ này thiếu cảnh liên tập. [Kế hoạch benchmark](TRANSLATION_V4_BENCHMARK_TEST_PLAN.md) · [Công cụ](../../tools/phase1b/README.md) |

**Ngưỡng đề xuất để đổi mặc định.** Không có ca lẫn bộ, lộ dữ kiện tương lai, dùng thông tin chờ duyệt hoặc ghi đè quyết định editor. Trên bộ độc lập, mục tiêu giảm ít nhất 20% số bóng cần sửa vì dịch, không tăng số lỗi nghĩa nghiêm trọng và chi phí API trung bình mỗi bóng. Báo cả số tuyệt đối và độ bất định theo cảnh. Nếu mẫu có quá ít lỗi hoặc kết quả chưa rõ, giữ cấu hình cũ và thu thập thêm cảnh. Thống kê chi phí pre-scan và tóm tắt riêng rồi cộng vào tổng chi phí theo tập.

## Tích hợp app và quay lui

Python tiếp tục quản lý project, SQLite, kiểm nguồn và tạo yêu cầu dịch. Photoshop và app desktop dùng chung thao tác đọc vai, duyệt đề xuất và xem ngữ cảnh. Mỗi tính năng có cấu hình theo lượt để tắt riêng. Thử lại lịch sử cũ, backup/restore và vô hiệu cache khi thay đổi quyết định. Đường xuất PSD/PDF từ bản đã lưu hoạt động độc lập với dịch mới. [Kế hoạch app](MMT_DESKTOP_EXPORT_PLAN.md)

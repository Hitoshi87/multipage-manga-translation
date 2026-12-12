# Translation V4 · Character Profile và ngữ cảnh nhân vật

Ngày 10/12/2026. Đọc bốn project production, chọn profile bằng `run.profile_revision`, đối chiếu nguyên văn từng trường với `run.compiled_system`. Mỗi project có một run và một revision profile. Phân tích chỉ dùng JSON đã lưu và mã nguồn tại working tree `52ff22c` (gồm thay đổi local đã bàn giao). Các số đếm dưới đây không sử dụng nhãn do người chấm tạo.

## Vì sao cast_prompt trống?

Trên cả bốn project, trường `cast` vắng ở cấp project, profile chứa chuỗi `cast_prompt` rỗng và prompt đã biên dịch không chứa tiêu đề cast. Giá trị rỗng phù hợp với mặc định của `save_profile`. Không có bản phân tích nhân vật được lưu để render. Snapshot không ghi lịch sử nhấn nút nên không xác định được người dùng đã từng thử chạy phân tích hay một lần gọi đã thất bại.

Luồng RPC `cast_analyse` gọi `analyse` rồi `apply`. Đây là thao tác riêng, có dùng provider. Mặc định nó lấy thoại từ sáu trang đầu đã index, tối đa 12.000 ký tự theo ngân sách của bộ thu thập, bỏ các segment bị loại và lưu các đề xuất với ID bằng chứng. Nó yêu cầu thực hiện trước khi có nhóm đã dịch xong trong run cuối. `render_prompt` lấy đề xuất mức medium/high hoặc mục đã xác nhận, bỏ mục bị từ chối, gắn nhãn HINT/CONFIRMED và có thể ghi quan hệ theo hai chiều. `apply` lưu revision khi văn bản thay đổi. [cast.py](../../manga_ai/translation/cast.py), [cli.py](../../manga_ai/cli.py)

Ngay cả khi profile có cast, `compose` hiện chủ động bỏ trường này để ngăn thông tin trang sau lọt vào prompt toàn tập. `unsafe_cast_snapshot` và `effective_profile` còn chặn chạy tiếp bằng snapshot cũ đã nhúng cast toàn cục. Tạo profile nhân vật riêng lẻ vì vậy chưa đủ để thay đổi đầu ra V4. [prompts.py](../../manga_ai/translation/prompts.py), [service.py](../../manga_ai/translation/service.py)

## Dữ liệu đã quan sát

| Vol | Profile / prompt (tiền tố revision) | Ký tự general / glossary / address | Segment nguồn có hai vai unknown | Bản dịch lưu | Bóng có cờ speaker_unclear | Nhóm có memory / prior IDs / ledger đầu ra |
|---|---|---|---:|---:|---:|---|
| 31 | 6c58d7183c / 50f8e1f07f | 264 / 331 / 371 | 1.004 | 969 | 10 | 81 / 87 / 56 trên 88 |
| 32 | 6c58d7183c / 50f8e1f07f | 264 / 331 / 371 | 898 | 866 | 8 | 84 / 86 / 52 trên 87 |
| 33 | 6c58d7183c / 50f8e1f07f | 264 / 331 / 371 | 937 | 904 | 16 | 84 / 89 / 49 trên 90 |
| 35 | 06fef01ba5 / 3ff7cb6f5c | 0 / 278 / 0 | 145 | 130 | 0 | 9 / 9 / 5 trên 10 |

331 và 278 là **số ký tự** Unicode của văn bản glossary. Vol 31–33 có một dòng glossary, Vol 35 có 14 dòng sau khi bỏ khoảng trắng hai đầu. Mọi trường general/glossary/address khác rỗng trong bảng đều có nguyên văn trong prompt hệ thống đã lưu. Cả bốn profile bật dialogue review, đặt group_size = 20 và context_segments = 12. Vol 35 có prompt và chính sách khác, nên cần báo cáo thành tầng riêng.

Các khóa memory/prior được đếm trên attempt cuối của nhóm (`dialogue_memory_ids`, `context_translation_ids`). Ledger đếm nhóm trả về ít nhất một term. Điểm đo đó không chứng minh term đã được truy xuất ở nhóm sau, dịch đúng hoặc cải thiện kết quả.

## Series Profile, vai thoại và ký ức được sử dụng ở đâu?

- `compose` lấy general prompt, style, ví dụ, localization policy, glossary và address policy khác rỗng vào các section riêng. Address policy có hướng chỉ áp dụng khi cảnh chứng minh người nói và người nghe. Template duy trì tên và xưng hô còn chịu ảnh hưởng của các quy tắc chung. Chuỗi hệ thống cùng revision được đóng băng lúc tạo run. Integrated Review nhận cùng system, thêm chỉ thị review và cặp bản nháp với ID. Khi vượt ngân sách ký tự nó có thể lược bớt ngữ cảnh. [prompts.py](../../manga_ai/translation/prompts.py), [service.py](../../manga_ai/translation/service.py), [continuity.py](../../manga_ai/translation/continuity.py)
- Mỗi segment nguồn trong bảng có cả `speaker` và `addressee` với `status=unknown, candidate=null`. Trên cả 2.869 bản dịch lưu, không có hai khóa vai tường minh và không có trạng thái human_approved. Cờ `speaker_unclear` ghi nhận bất định, không cung cấp tên người. Payload target và mục trong dialogue memory gán vai `unknown`. Nhánh QA đọc riêng speaker nguồn có trạng thái confirmed/verified để so cách xưng hô với bóng trước khi cùng người. [grouping.py](../../manga_ai/translation/grouping.py), [continuity.py](../../manga_ai/translation/continuity.py), [service.py](../../manga_ai/translation/service.py)
- `completed_before` kiểm cả target và context của nhóm trước theo thứ tự đọc. `dialogue_memory` ưu tiên human_approved, tối đa 18 mục và lùi tối đa năm ordinal trang, lọc nguồn stale và các cờ rủi ro. `run_group` tránh trùng prior translations và giới hạn kích thước payload. `causal_ledger` lấy tối đa 24 cặp thuật ngữ còn khớp nguồn và kết quả trước, nhãn unverified_draft. Có thể dùng các ID đã lưu để truy lỗi cụ thể xem một cách dịch trước đã lan sang trang nào. [grouping.py](../../manga_ai/translation/grouping.py), [ledger.py](../../manga_ai/translation/ledger.py), [service.py](../../manga_ai/translation/service.py)

## Điều kiện để thử cải tiến

Khi editor hoàn tất chấm mù, đối chiếu lỗi thực tế với bằng chứng ảnh, cặp vai thật, glossary, address policy và các ID ngữ cảnh sẵn có. Với lỗi do quy tắc tên hoặc xưng hô còn thiếu, có thể thử profile hiện có trên một bản sao được phép chạy. Với lỗi do một bản nháp trước bị dùng lại, kiểm tra dữ liệu duyệt nghĩa H0/P2 và giới hạn truy xuất theo trang tại thời điểm dịch. Với lỗi do khó nhận diện nhân vật dù văn bản đầy đủ, đo riêng các ca editor cần ảnh. Một phép thử cast cần xác định được thời điểm bằng chứng có hiệu lực trước khi truyền vào prompt.

Về cấu trúc, `run_group` đã tách draft và review, giữ thời gian, usage, trạng thái lỗi và bản nháp. Đây là điểm có thể so sánh một phương án selective review sau này. Để ra quyết định phải tính Helped/Hurt trên ca editor chấm, thời gian sửa tay và chi phí nhóm thực tế, tách OCR, review failed, tỷ lệ bóng thay đổi và tầng profile. Quy tắc lựa chọn nhóm chỉ được dùng tín hiệu có sẵn **trước** khi chạy review. Ví dụ cờ do review tạo hoặc việc hai bản khác nhau chỉ dùng để phân tích hồi cứu. Mẫu dev cố ý lấy quá nhiều ca có thay đổi và sửa lịch sử nên tỷ lệ thô của 120 bóng không ước lượng trực tiếp cho toàn volume. Test Plan đặt điều kiện cho nhóm ít rủi ro và yêu cầu bảo toàn chất lượng ở nhóm nhiều rủi ro; mọi xác nhận held-out phải chờ đóng băng phương án. Hiện chưa có quyết định editor để đánh giá hiệu quả nhân quả, mở khóa gói mới hoặc xác nhận tiết kiệm thời gian.

## Dấu vết đối chiếu

SHA-256 của project JSON dùng trong audit, theo thứ tự Vol 31, 32, 33, 35:

```text
15323aa4b83f8dd9ee4e18282dd246958fa35b01cfa81877f9a12a1d65cfee02  project_f0ff74fc1153db8a.json
1a801eccaa50ae38ef474864cb0e6cfd80edb6d24bf8aecaa287c3741b678498  project_505f1c4cc14f311e.json
c88375a374f4be4dda1d0c28d1d7fc3e9efda0038620c8658b8bd98453ee977a  project_ae7096fd75be6aaf.json
61215f69c767626f2934e375d3dec252e6677f7937498a83a2640b4c473908b2  project_e1732ead21249f9f.json
```

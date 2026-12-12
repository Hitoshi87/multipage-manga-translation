# RH3 · Đề xuất ghi fixture API replay

**Chờ review.** Bản ghi chỉ nhằm tái lập request/response theo stage của lần chạy được phép lưu. P1 tiếp tục là trace đo thời gian và tài nguyên, khóa nối bằng ID request/run/group.

## Dữ liệu còn từ Vol 34

- Provider trả content assistant và metadata sau khi đọc response. Draft V4 chỉ gọi `save_draft` sau khi parse và validate thành công. Cache lưu raw content theo chữ ký một bản draft của mỗi group, cùng target và metadata. Có thể ghi đè cache khi signature khác và ghi file có thể lỗi. 83/87 nhóm Vol 34 có cache thật. Bốn nhóm thiếu đều có lỗi 402 và chưa có result. Không có tín hiệu cho thấy bốn file cache từng tồn tại.
- Integrated Review xử lý raw trong bộ nhớ, giữ status/metadata/retry reason và output sau validate/QA. Snapshot song ngữ lưu bản trước/sau xử lý. Vision lưu bằng chứng OCR đã chuẩn hóa theo segment và số liệu nếu có. Lượt fail có error hoặc excerpt giới hạn theo nhánh. Những contract này giải thích có nội dung và timing cho một số stage nhưng thiếu raw response từng request.
- P1 JSONL dùng allowlist ID/counter/timing/RSS/bytes, có thể ghép yêu cầu JSX và dispatch Python. File bridge `request.json`/`response.json` là IPC cấp operation. Kiểm 85 cặp Vision của Vol 34 không thấy raw provider body hay latency. Ghi lại toàn bộ worker log sẽ không thay thế bản ghi ở boundary provider. [Provider](../../manga_ai/translation/providers.py) · [Draft cache](../../manga_ai/translation/bilingual.py) · [Review](../../manga_ai/translation/continuity.py#L129) · [Vision](../../manga_ai/translation/service.py#L700) · [Trace P1](../../manga_ai/perf_trace.py)

## Contract đề xuất

| Phần | Trường đề xuất |
|---|---|
| Nhận dạng lần gọi | `schema_version`, stage, run/group/page/request ID, attempt ordinal, dấu thời gian và loại fixture. Một journal cho mỗi attempt thật. Phân biệt lần retry compact, response late, cancel, timeout, cache hit và API call mới. |
| Canonical request digest | SHA-256 trên dạng canonical có version, UTF-8 và key sắp xếp. Giữ thứ tự list/message, phân biệt field vắng/null và ghi cấu hình có tác động lên payload như model, temperature, response format, token limit, thinking, schema parser. Với ảnh, hash byte chính xác trong từng phần theo thứ tự, giữ MIME, kích thước và crop revision, bỏ bytes ảnh khỏi recorder. Digest trước khi thêm authorization. |
| Provenance | Provider kind, service alias hoặc endpoint đã bỏ credential/query, model request/return và revision do nhà cung cấp công bố nếu có. Alias động ghi revision unknown. Ghim prompt/system revision, ordered source revisions, context/profile revision, image digest và backend/parser schema tương ứng. |
| Kết quả có đủ để replay | Lưu nguyên assistant content cần cho parser ở chế độ replay payload, theo từng stage (Vision, draft, Integrated Review, shorten/repair nếu chạy). Kèm schema, HTTP status hoặc typed error, finish reason, usage, elapsed time và nhánh retry. Ghi lỗi bằng dữ liệu có cấu trúc. Với malformed reply chỉ giữ phần cần tái hiện parser nếu người dùng cho phép, theo cùng ngân sách và chính sách payload. |
| Khả năng replay | Chỉ chọn theo stage, digest canonical, nguồn, model/schema và thứ tự attempt. Digest lệch hoặc schema chưa hỗ trợ thì báo thiếu/không tương thích. Cache hit chỉ tham chiếu về attempt gốc nếu còn giữ nguyên fixture. Replay khóa mạng ngoài; delay lấy từ timing ghi được. Lỗi bị lược payload chỉ có thể kiểm classification nếu đủ metadata. |

## Mặc định, retention và giới hạn

- Mặc định **tắt**. Profile có thể chọn metadata-only hoặc lưu payload cần thiết cho replay trong một run đã duyệt. Metadata-only ghi digest và timing, phù hợp kiểm coverage, chưa đủ chạy parser replay.
- Chỉ đọc những trường allowlist từ request thật. Loại Authorization, cookies, key, token, URL có query và header ngoài danh sách. Không lưu ảnh, base64, system prompt hoặc request body theo mặc định. Raw response có thể chứa thoại và văn bản nhạy cảm. Payload mode cần lựa chọn rõ và lưu riêng trong thư mục local được giới hạn quyền và loại khỏi source bundle. Khi redaction buộc phải đổi payload cần cho parser, giữ metadata và gắn unavailable cho strict replay.
- Ngưỡng đề xuất để review là **30 ngày**, **64 MiB mỗi run**, **512 MiB toàn bộ**, kèm giới hạn mỗi response. Khi vượt cap, đánh dấu fixture incomplete và tiếp tục ghi metadata nhỏ nếu còn ngân sách đã cấp. Runner replay chỉ dùng payload bắt nguyên vẹn. Ghi file riêng theo attempt và commit bằng temp/replace, giữ bản đang được pin cho phép thử. Dọn file hết hạn trong thư mục recorder bằng thao tác được cấu hình cho recorder.
- Cần test digest đổi khi đổi source/prompt, khác ảnh dù cùng tên, cùng canonical qua thứ tự key khác, retry compact, writer đầy đĩa, nửa record, redaction, metadata-only, hết hạn, chạy lại bằng fixture đúng và từ chối mọi fixture lệch. Recorder chưa được đưa vào production.

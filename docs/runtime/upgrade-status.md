# Hướng dẫn nâng cấp và trạng thái kiểm thử MMT

Lịch sử dưới đây bắt đầu từ Engine 1107 và mốc `8a33183`. Bản nâng cấp & kiểm toán **MMT V7** (18/12/2026) đã được gộp lên `main`; xem [Lịch sử thay đổi](../../CHANGELOG.md), [MMT_PROGRESS.md](../../MMT_PROGRESS.md) và [hướng dẫn V7](optimal_workflow_guide.md).

## Đợt 6.4.1 · Visual QA sau dịch (Beta)

Trong **Duyệt bản dịch**, chọn **Visual QA · Rà vùng nghi ngờ** hoặc **Rà cả trang**. Rà vùng nghi ngờ dựa vào cờ dịch, cách gọi người nghe, bất đồng OCR và câu Nhật có dấu hiệu bỏ lửng. Trang không có ứng viên được bỏ qua. Vùng được chọn dùng ảnh có lề giữ ngữ cảnh. Rà cả trang phù hợp khi muốn kiểm các lỗi không có cờ.

Màn hình xác nhận hiển thị nơi nhận, số vùng và số mục ngữ cảnh trước khi gửi. Khi thiết lập Series Memory, Visual QA lấy vai editor đã duyệt, gồm vai xác nhận từ Smart Vision, và dữ kiện có hiệu lực theo từng vùng. Story RAG tuân theo chế độ của profile. Dùng OCR độc lập và kết quả OCR ảnh còn khớp revision để phát hiện bất đồng. Bản dịch giữ trạng thái chờ editor xác nhận. Đề xuất đổi tên, đổi số người hoặc mâu thuẫn nguồn có thể bị khóa chép nhanh.

Trên bản phát lại Vol 26, rà tập trung chọn 18/67 vùng trên 9/12 trang. Còn 17 vùng đưa vào hàng rà. Hai phiếu Carbon cũ chưa cho thấy giảm tổng lỗi khi mô phỏng chép đề xuất qua các bộ lọc mới.

## Đợt 6.1–6.3.1 · Smart Vision hỗ trợ vai thoại (Beta)

1. Lưu profile API HTTPS tương thích OpenAI có model đọc được ảnh. Có thể giữ chế độ dịch chỉ văn bản cho QA v7.4. Mở **Series Memory → Vai từ ảnh · Beta**. Quét MAGI và gán ID mẫu từ trang trước của cùng tập. Khi không bấm Smart Vision, quét MAGI vẫn chạy tại máy.
2. Chọn **Smart Vision · Bổ sung vai thiếu…** trên một trang. Xem nơi nhận, model và số mục trước khi xác nhận. Mỗi lần chưa có cache có thể tốn phí một yêu cầu. MMT gửi ảnh trang đánh số, tối đa 12 ảnh mẫu từ các trang trước, ảnh thu nhỏ của trang liền trước nếu cùng chương, OCR và ID tạm. Ảnh trang có thể chứa cả nội dung ngoài vùng thoại. Không gửi SQLite. Bước này có quyền gửi ảnh riêng kể cả khi dịch chỉ văn bản. Không có mẫu hoặc không thiếu vai phù hợp thì bỏ qua.
3. So với ảnh và kiểm tra người mới, người ngoài khung, chỗ đổi cảnh và các xung đột. Giữ trống vai chưa rõ. Từ 6.3.1, khi có phản hồi Smart Vision hoặc cache hợp lệ, bộ lọc tại máy đối chiếu mẫu, liên kết MAGI, khung và lượt thoại. Bộ lọc có thể đổi hoặc bỏ gợi ý chưa duyệt. Xem cặp trước đối chiếu, nhân vật trong khung và lý do. Vai đã nhập được giữ nguyên. Xác nhận OCR và đăng ký lại trang trước khi ghi vai. Khi editor xác nhận, project lưu quyết định và liên kết bằng chứng. Đề xuất xưng hô hoặc quan hệ thủ công khớp chiều đã xác nhận sẽ lưu thêm mã ảnh và model trong SQLite. Dữ kiện vẫn chờ duyệt riêng. Không tự suy quan hệ từ ảnh.
4. Cache nằm ở `.mmt-visual/` trong thư mục project và có thể chứa thông tin truyện. Phiếu sai model, sai mã trên ảnh hoặc trùng ID bị từ chối. Quét lại nếu nguồn hoặc mẫu thay đổi. Cần kiểm tra giá API của profile đang chọn. Hạn mức của benchmark chỉ áp dụng cho lần chạy thử.

Trên 180 vùng phát triển Vol 31–33, theo thứ tự MAGI → Smart Vision 6.3 → 6.3.1, cặp đúng tăng 15 → 55 → 84 trên 128 cặp có nhãn. Số vùng cần thao tác 139 → 98 → 69 và số vùng sai 6 → 57 → 10. Đợt 6.3.1 dùng lại 28 phản hồi cũ. Chưa kiểm trên mẫu độc lập. Chưa bật mặc định. Chưa đo ảnh hưởng lên chất lượng dịch hay thời gian editor.

## Đợt 1.5 · QA v7.4 đổi người nghe và kiểm tra tên (Beta)

Trong Series Memory, bật các tùy chọn đến v7.3 rồi chọn **QA v7.4 · Đổi người nghe, tên công ty và tiếng lóng**. Bắt đầu lượt mới. Cấu hình `series_memory.turn_review: true` dùng schema 11, mặc định tắt. Các lượt v7.3 vẫn dùng schema 10.

Trong **Xác nhận vai OCR**, chọn đối thoại, nhập ID người nghe đầu. Nếu đổi người nghe trong cùng bóng, nhập cụm tiếng Nhật bắt đầu vế sau và ID người nghe mới. Cụm này cần xuất hiện đúng một lần, sau phần đầu. Toàn bóng giữ nguyên ID. Kiểm tra lại khi thay OCR hay gán lại vai. Khi chưa xác nhận, tool chỉ gợi ý chuyển vai với một số mẫu gọi trực tiếp. Không lấy gợi ý đó làm dữ kiện đã duyệt. Bóng có mốc đổi người nghe hoặc gợi ý đổi vai sẽ bỏ qua sửa tự động của v7.2.

Tool so một số tên công ty với cách đọc đã duyệt và furigana có nguồn đúng bóng. Nếu không có chứng cứ đủ rõ, tên vẫn cần rà dù bản dịch trông hợp lý. Kiểm tra thêm tiếng lóng có thể bị hiểu thành tên, hành động bỏ lửng và lời ngập ngừng. Xem `turn_checks` trong payload xem trước, cùng cảnh báo QA sau Review.

Khi chạy benchmark, `tools/blind_review.py` kiểm ID phiếu, trích dẫn từ câu Nhật, nhãn không chắc chắn và các trường hợp bản dịch giống nhau nhưng bị chấm khác. Hai lượt đổi chỗ X/Y theo từng bóng. Bất đồng hoặc thiếu dẫn chứng được giữ riêng để rà. Phiếu đồng thuận vẫn có thể sai. Không dùng điểm máy để tự duyệt bản dịch.

## Đợt 1.5 · QA v7.3 theo vai và cảnh (Beta)

Chọn dịch văn bản và kiểm tra sau mỗi nhóm. Trong Series Memory, bật QA ngữ cảnh, Story RAG Exact hoặc E5, QA v7.1, v7.2 rồi **QA v7.3 · Vai, độc thoại và chuyển cảnh**. Tạo lượt mới. Tùy chọn `utterance_context: true` trong `series_memory` chọn schema 10. Mặc định tắt. Để dùng cùng cấu hình thử nghiệm, chọn Exact và bật thêm lọc câu trước theo cảnh.

Trong **Tải OCR → Xác nhận vai OCR**, nhập ID người nói và người nghe. Chọn đối thoại, suy nghĩ, lời kể hoặc chưa rõ. Để trống người nghe cho lời nghĩ và lời kể. Có thể nhập vai được nhắc tới và đánh dấu bóng mở cảnh. Nhãn chỉ dùng tại bóng đã xác nhận, gắn với phiên bản OCR, phạm vi series và cặp vai. Thay đổi nội dung OCR hoặc cặp vai thì cần kiểm lại. Không tự nhận lời thiếu người nghe là độc thoại.

Vai và quan hệ đã duyệt được đính kèm từng bóng khi có dữ kiện phù hợp trong giới hạn gửi. Bộ lọc Story RAG dùng mốc do editor đánh dấu, một số dòng chỉ thời gian hoặc địa điểm và dữ kiện cảnh mới hơn của cùng nhân vật. Cảnh và sự kiện cũ không còn được chọn chỉ vì trùng nhân vật. Vẫn có thể truy xuất nếu câu Nhật nhắc trực tiếp từ khóa cũ. Lọc trước cả Exact và E5. Xem `story_rag.ranking.filtered_by_scene` trong kết quả xem trước. Tóm tắt chương có phạm vi riêng.

Nếu không còn bóng nào có cả Memory và Story RAG, kiểm tra v7.1 sẽ dừng nhóm. Rà dữ kiện cảnh hiện tại và nguồn đã duyệt trước khi chạy tiếp. Cảnh báo về xưng hô hoặc nghĩa được đưa vào Review khi còn chỗ. Mọi phê duyệt vẫn do editor thực hiện.

Lượt v7.3 mới ghi `compact_fact_budget` để tính giới hạn 2.400 ký tự của Series Memory và 1.200 ký tự của Story RAG theo ID ngắn gửi đi. ID gốc vẫn dùng khi lưu và đối chiếu. Giới hạn tổng của profile vẫn áp dụng. Lượt cũ không có cờ này giữ cách tính cũ.

## Đợt 1.5 · QA v7.2 sau Review (Beta)

Trong cấu hình dịch, chọn chỉ văn bản, bật kiểm tra sau mỗi nhóm và bật ngữ cảnh theo cảnh để dùng cùng thiết lập thử nghiệm. Trong Series Memory, bật QA ngữ cảnh, chọn Story RAG Exact, bật QA v7.1 rồi chọn **QA v7.2 · Sửa sau Review và chờ duyệt**. Bắt đầu lượt mới. Bỏ chọn v7.2 để dùng lại v7.1. Đợt 5 vẫn là Beta.

Khi bật `repair_context: true` cùng `require_context: true` và tắt v7.3, lượt mới dùng schema 9. Bước này chạy cục bộ sau Review thành công, không gọi thêm API. Khi dịch trực tuyến, chi phí Draft và Review thông thường vẫn áp dụng. Phải có OCR đã xác nhận và cả hai nguồn ngữ cảnh gắn đúng ID. Tool kiểm tra quy tắc xưng hô theo chiều, tên theo furigana đã xác nhận, cụm từ sai nghĩa và trường hợp Review làm mất câu hỏi. Vai gợi ý từ ảnh cần xác nhận trước. Không dùng đề xuất học từ sửa tay chưa duyệt.

Câu đã chỉnh nằm trong bản dịch của nhóm và luôn ở trạng thái chờ duyệt. Xem câu Review gốc, câu đề xuất, lý do và mã dữ kiện trong phần ngữ cảnh nhóm. Kiểm tra trước khi xuất. Tool không tự duyệt hay ghi sửa đổi thành dữ kiện mới. Hai lần thử giữ riêng chưa ghi nhận giảm lỗi trước khi chỉnh trên mẫu, nên giữ mặc định tắt.

## Đợt 5 · Tên và Story RAG (Beta)

Trong **Series Memory**, chọn **Tắt** (mặc định), **Exact** hoặc **E5 ngoại tuyến**. Tắt Story RAG vẫn có thể dùng tên và cách xưng hô của Series Memory. Exact ưu tiên cụm từ, tên được duyệt cho đúng bóng, vai và quan hệ có hướng. E5 bổ sung kết quả ngữ nghĩa sau Exact, từng lượt tối đa 8 bóng × 24 dữ kiện. Giới hạn gửi vẫn là 4 dữ kiện Story RAG và 1.200 ký tự trong ngân sách chung. Lỗi model hoặc ma trận điểm sẽ bỏ toàn bộ kết quả ngữ nghĩa của nhóm. Xem số lượt, số cặp đã xét, lý do và bằng chứng trong phần xem trước. Điểm ưu tiên Exact và độ tương đồng E5 dùng thang khác nhau.

Với hồ sơ **The Chef**, chạy lượt mới để dùng tên Ajisawa cho 味沢 và giữ Shinjuku cho 新宿. MMT tạo phiên bản hồ sơ mới khi cần, giữ lịch sử cũ. Những mục bộ nhớ có dấu hiệu ép tên cũ bị bỏ qua khi truy xuất và hiện mã để editor kiểm tra. Không tự ghi đè quyết định duyệt. QA chỉ đổi khi có chữ Nhật xác nhận, số lần khớp và không lẫn địa danh. Cần rà cảnh thiếu tên gốc hoặc OCR bất nhất.

Đối chứng ngoại tuyến trên 171 bóng Vol 31–33 cho thấy Exact và E5 bổ sung đúng bốn tóm tắt. Không ghi nhận thêm tên hoặc cách xưng hô so với chỉ dùng Series Memory. Bài thử nhóm dài còn truy xuất thừa. Giữ E5 ở Beta, chưa kết luận về chất lượng dịch qua API.

## Đợt 4 · Tóm tắt và học sửa tay (Beta)

Trong **Series Memory**, đăng ký chương sau khi xác nhận OCR. Chọn trang cuối muốn rà, bấm **Tóm tắt và học sửa tay…**. Để trống ô cụm từ để tự chọn một chủ đề lặp lại, hoặc nhập cụm từ Nhật từ 2 đến 40 ký tự. Xem trước không ghi dữ kiện.

- Tóm tắt trích các câu có cùng chủ đề từ 2–4 trang đã kiểm trong cùng chương, theo thứ tự đọc đến trang đã chọn. Có thể thêm lượt đáp liền sau nếu cùng cặp vai đã xác nhận. Tool dùng bản Việt đã duyệt nghĩa qua nhập sửa tay khi có, còn lại dùng nguồn Nhật. Đoạn trích có thể chỉ ghi nhận lời gọi tên. Hãy biên tập lại khi thiếu diễn biến quan trọng.
- Với sửa nghĩa đã duyệt qua **Nhập sửa tay**, tool đối chiếu mã vùng, OCR và bản dịch hiện hành. Đề xuất tên cần người nghe đã xác nhận, cách gọi tên trong tiếng Nhật và tên tương ứng trong bản Việt. Đề xuất xưng hô cần đủ hai vai đã xác nhận và cấu trúc trực tiếp. Chỉnh dàn chữ, xuống dòng thuần túy hoặc ghi chú không tạo quy tắc tên hay xưng hô.
- Kiểm tra câu trước và sau, trang, vùng, phiên bản OCR và các dòng glossary liên quan. Chọn **Đưa vào danh sách chờ duyệt**. Tại danh sách fact, có thể sửa nội dung, duyệt, từ chối hoặc thu hồi. Đề xuất trùng cùng nguồn và quyết định sẽ giữ trạng thái cũ. Khi đổi OCR hoặc phản hồi làm bằng chứng không còn khớp, tool ngừng dùng dữ kiện đó.
- Bật Story RAG Exact hoặc E5 để dùng tóm tắt đã duyệt cho lượt dịch sau. Vai từ ảnh có thể dùng tên đã duyệt để nhận ra lời gọi. Quy tắc xưng hô chỉ dùng khi xác định đúng chiều người nói → người nghe. Tóm tắt không tự gán vai. Tính năng không thay đổi trọng số model, không tự sửa glossary.

## Đợt 3 · Vai từ ảnh (Beta)

1. Trong **Series Memory**, mở hoặc đăng ký tập, nhập người duyệt và chọn trang. Bấm **Vai từ ảnh · Beta**. Cần model MAGI đầy đủ trên máy. Lần đầu nạp model có thể mất hơn một phút. Nút **Quét tối đa 12 trang** tính trước đặc trưng hình ảnh, bỏ qua trang được bảo vệ.
2. Trên ảnh, màu xanh đánh số nhân vật, màu đỏ chỉ vùng OCR. Chọn **Gán / bỏ ID mẫu theo số hình** rồi nhập ID nhân vật đang dùng trong bộ truyện. Để trống ID để bỏ mẫu. Một người có thể có nhiều mẫu. Mẫu lưu trong project theo bộ, ấn bản, thứ tự, vị trí và ảnh. Chỉ dùng mẫu ở trang hiện tại và các trang trước của cùng project. Gán mẫu không duyệt vai thoại.
3. Chọn câu để xem gợi ý nói → nghe, lý do và vai đã duyệt. Ảnh nhiều người, người ngoài khung hoặc người chưa có mẫu có thể gây nhầm. Khi OCR chưa xác nhận, chỉ xem được gợi ý. Xác nhận OCR và đăng ký lại trang trước khi lưu vai. Chọn **Kiểm tra và xác nhận hai vai** để sửa từng ID. Để trống vai chưa rõ. Dữ kiện Story RAG vẫn cần quy trình duyệt riêng.

Chức năng này chạy ngoại tuyến theo yêu cầu, mặc định không chạy khi dịch. Không cần bật QA v7.1. Ảnh xem trước và đặc trưng hình được lưu cục bộ ở `.mmt-visual/` bên cạnh project. Không chia sẻ thư mục này nếu không muốn chia sẻ ảnh truyện. Pre-scan OCR cũ vẫn dùng được riêng. Muốn gửi vai đã xác nhận khi dịch, bật QA ngữ cảnh trong Series Memory.

## Đợt 2 · Ngữ cảnh theo cảnh (Beta)

Trong profile dịch, chọn **Beta · Lọc câu trước theo cảnh, giữ hỏi–đáp và lời nối trang** rồi **Tạo lượt mới**. Tương ứng với `scene_context: true` ở cấp profile. Mặc định tắt. Lượt đang chạy giữ cấu hình cũ. Tùy chọn này dùng được độc lập với Series Memory, Story RAG và QA v7.1. Bật Integrated Review nếu muốn rà lại bản nháp.

- Bộ lọc chỉ xét cửa sổ câu trước đã cấu hình. Tool dùng thứ tự đọc, khung tranh, dấu hỏi, câu bỏ lửng, liên kết lời trích và một số mốc thời gian tiếng Nhật đã kiểm nguồn. Đây là quy tắc chọn câu, chưa xác định được mọi lần đổi cảnh bằng hình ảnh.
- Câu Nhật được gửi một lần và ghép với bản Việt theo ID. Chế độ này bỏ danh sách `dialogue_memory` bổ sung ngoài cửa sổ, nên có thể thiếu lời nhắc từ xa. Với hội thoại dài, tăng số câu trước hoặc bỏ chọn bộ lọc khi tạo lượt mới. Dữ kiện Series Memory và Story RAG vẫn theo cấu hình riêng.
- Mở **Xem context nhóm** để kiểm tra dự kiến và đối chiếu từng yêu cầu Draft, Review đã ghi. Khi Review phải cắt câu ưu tiên cao vì thiếu chỗ, cảnh báo `dialogue_scene_omitted` yêu cầu xem lại nhóm. Số ký tự chỉ đo nội dung tin nhắn văn bản. Chi phí cần dựa trên token thực tế.

## Vai đã duyệt và kiểm nghĩa thử nghiệm

### Đợt 1.5 và kiểm tra yêu cầu HTTP

Trong Series Memory, chọn QA ngữ cảnh, chọn Story RAG Exact hoặc E5, rồi đánh dấu **Beta · QA v7.1** cho lượt mới. Cấu hình tương ứng là `context_qa: true`, `story_mode: "exact"` hoặc `"semantic"` và `require_context: true` trong `series_memory`. Bật Integrated Review riêng để chạy cả hai bước. Mặc định vẫn tắt v7.1. Khi chỉ bật QA ngữ cảnh, lượt mới tiếp tục dùng v2.

- V7.1 dùng `context_qa_version: 8`. Lượt đang chạy giữ phiên bản đã lưu. Với nguồn Nhật đã kiểm, QA đối chiếu furigana do người dùng xác nhận ngay tại bóng có tên, cách xưng hô theo chiều đã duyệt, biệt danh, thuật ngữ và một số trường hợp đảo vai hành động. QA không suy cách đọc từ kanji hay tự lấy cách đọc từ bóng trùng chữ. Khi thiếu chỗ, Review có thể bỏ gợi ý phiên âm trước khi cắt ngữ cảnh. Cách đọc gốc vẫn được giữ.
- Cảnh báo được gửi cho Integrated Review khi đủ chỗ và được kiểm lại sau biên tập. Lỗi còn lại chuyển sang danh sách cần xem. Hãy kiểm tra ảnh và sửa tại nguồn nếu OCR sai. Không có cảnh báo chưa đủ để kết luận bản dịch đúng, nhất là với nguồn chưa duyệt. Bản này mới được kiểm tra ngoại tuyến.

- Xem trước nhóm để biết số bóng khớp cả hai nguồn. Nếu không có bóng chung, tool dừng trước Draft. Khi chạy Review, nếu thu gọn vẫn không vừa mà phải bỏ dữ kiện, tool dừng trước yêu cầu Review. Draft có thể đã phát sinh phí. Nhóm đạt điều kiện vẫn có thể chứa bóng chưa có ngữ cảnh riêng. Trang được bảo vệ vẫn bị lọc.
- Từ v6, khi còn chỗ, `turn_context` đặt vai và cách xưng hô đã duyệt cạnh đúng câu đã kiểm nguồn. Chỉ dùng cặp theo đúng chiều người nói → người nghe, bỏ qua lời trích và cặp mâu thuẫn. Các cảnh báo chỉ yêu cầu kiểm lại.
- V7 bổ sung đối chiếu tên gọi người nghe khi họ và họ tên đã duyệt khớp nhau, rà vai thầy trò và từ tiếng Anh lẫn trong lời thoại. Nếu còn chỗ, `output_ids` nhắc thứ tự trả kết quả. Với yêu cầu văn bản qua API, ID ngắn chỉ có hiệu lực trong từng yêu cầu. Tool đối chiếu danh sách đầy đủ trước khi khôi phục ID gốc và từ chối ID trùng, thiếu, lạ hoặc đảo vị trí. `wire_context.target_map` lưu ánh xạ, `payload_sha256` đối chiếu dữ liệu thực gửi và `logical_payload_sha256` đối chiếu trước khi đổi ID. Nhóm gửi ảnh không dùng cách này.
- V7 đã được chấm mù trên 130 bóng Vol 41 và 34, chưa đạt mức giảm ổn định 20%. Sau đối chứng đã bổ sung cảnh báo về tỷ lệ, tên cá, vị trí trên sông và ngôi xưng trong lời khen, đồng thời giữ ID ngắn khi Review loại `output_ids` để vừa ngân sách. Không tự động phê duyệt bản dịch hoặc dữ kiện.
- Với provider HTTP OpenAI-compatible và QA ngữ cảnh, phần ngữ cảnh API hiển thị trạng thái HTTP, số bóng của từng nguồn, số bóng có cả hai và SHA-256 phần thân HTTP khi nhận được phản hồi. Mã băm này bao gồm cả prompt và cấu hình trong thân yêu cầu. Không lưu khóa xác thực vào biên nhận. Trạng thái dùng lại chỉ về bản ghi lần gửi trước. Không suy ra model đã dùng hết dữ kiện.
- QA v3 bổ sung hướng dẫn đối chiếu chủ thể, người nghe, tên trong câu hỏi và cảnh báo vùng thoại trùng chữ chồng nhau trong cùng nhóm. Không tự xóa vùng. Thử trên 66 bóng Vol 36 chưa đạt mốc giảm lỗi 20% so với v2 cùng dữ kiện.

- Phiên bản 4 thêm liên kết dữ kiện theo bóng và kiểm tra chức danh, đại từ, nghĩa theo văn cảnh, đặc điểm nguyên liệu và đối tượng bị lược. Phiên bản 5 kiểm thêm khẩu ngữ, lời chào, kết quả, số lần, câu hỏi và chủ thể trong hai lượt liền kề. Khi đủ chỗ, `memory_refs` và `story_refs` đánh số từ 1 theo từng danh sách dữ kiện đã gửi. Nếu thiếu chỗ, đối chiếu `target_ids` trực tiếp. Các cảnh báo cần editor xác nhận. Chưa đạt ngưỡng nâng mặc định trên Vol 37 và 38.

### Thiết lập QA v2

Trong Series Memory, chọn **Gửi vai đã duyệt và ưu tiên kiểm nghĩa**, chọn **Bật cho lượt mới**, lưu profile rồi tạo lượt dịch mới. Cờ JSON là `series_memory.context_qa: true`. Mặc định tắt. Story RAG và Integrated Review là hai tùy chọn riêng. Cần bật Review nếu muốn model nhận yêu cầu kiểm nghĩa ở lượt hai.

- Xác nhận lại vai cũ thiếu bộ truyện, ấn bản hoặc timeline. Mỗi ID người nói và người nghe cần đúng phạm vi và bản OCR đã xác minh. Vai chưa chắc vẫn để trống. Quy tắc xưng hô cần đủ cặp theo đúng chiều. Mốc hiệu lực, dữ kiện chờ duyệt và trang giữ lại để đánh giá vẫn chịu bộ lọc cũ.
- Xem ngữ cảnh nhóm để phân biệt yêu cầu thực tế với bản xem trước. Mỗi lượt Draft và Review lưu ID vai, dữ kiện theo bóng, yêu cầu kiểm nghĩa và lý do rút gọn. Trường `payload_sha256` là mã băm JSON chuẩn hóa của phần dữ liệu tại nơi gọi provider, không bao gồm system prompt hoặc ảnh. Draft dùng lại có trạng thái `reused`. Nếu dữ liệu đổi trong khi dịch, hãy kiểm tra lại nguồn và tạo lượt mới khi cần.
- Khi thiếu chỗ, tool ưu tiên tên và xưng hô đã duyệt, rồi câu cần kiểm nghĩa trước ngữ cảnh cũ. Nếu vẫn không đủ, xem cảnh báo từng bóng. Kiểm phủ định, người hành động và thời điểm chỉ áp dụng cho một số mẫu rõ nghĩa. Tên duyệt ngay tại bóng nguồn chỉ được đối chiếu cục bộ sau dịch. Editor quyết định có sửa hay giữ cách lược tên tự nhiên.
- Lượt mới bật Beta lưu `context_qa_version: 2`. Với OCR đã xác minh, Review kiểm thêm câu hỏi chỉ hoạt động ở xa, tiếng gọi lặp ngay sau câu trước, tên gọi liên tiếp, tên sự kiện và cách giới thiệu theo cơ quan. Các gợi ý này dựa trên mẫu tiếng Nhật, cần kiểm lại theo hình. Review hiển thị chỉ dẫn bổ sung và lưu mã băm system. Các mã xác minh OCR nội bộ vẫn ở project và bản nháp. Khi mở lại lượt cũ, tool dùng phiên bản đã lưu.

## Xuất theo chương và chạy tiếp

Trước khi xử lý chương, MMT đối chiếu tên đích sau khi bỏ đuôi ảnh và chuẩn hóa Unicode, chữ hoa và chữ thường. Nếu hai trang cùng cho ra một tên, đổi tên trước khi tạo project. Đối với bản xuất có biên nhận, MMT thử ghi và tạo hard link trong thư mục tạm ngay trên ổ đích. Nếu bước này lỗi, kiểm tra dung lượng, quyền ghi và khả năng tạo hard link của ổ.

Photoshop mở lại từng file. Mở `.lettering.json` cạnh file để xem `native_check`. `type_layers` ghi kích thước và danh sách ID đã kiểm loại lớp chữ, nội dung và trạng thái hiển thị. Trang đã loại hết thoại có thể có danh sách rỗng. `dimensions_only` áp dụng cho PDF phẳng đi kèm PSD, hãy mở PSD để sửa chữ. `legacy` trong kết quả kiểm tra biểu thị biên nhận cũ thiếu thông tin kiểm từng lớp.

Khi chạy tiếp, MMT kiểm cả bộ file chờ công bố, kể cả khi chưa có file nào ở đích. Bản xuất mới lưu `export_review` trong sidecar để khôi phục cảnh báo clean, thứ tự đọc, độ tương phản và dàn chữ nếu mất checkpoint. Nếu file hoặc mapping đã thay đổi, trang chuyển sang trạng thái cần đối soát. Trạng thái `verified` xác nhận kết quả kiểm file. Cảnh báo biên tập vẫn cần được xem trong báo cáo.

## Chạy và kiểm tra sau khi cập nhật

1. Làm theo [hướng dẫn cài đặt](installation.md), tạo môi trường Python riêng và chạy `doctor` trước khi dùng Photoshop. Model được quản lý riêng theo manifest và checksum. Xem [thông báo về model](../../models/NOTICE.md) trước khi tải hoặc sử dụng.
2. Mở `Photoshop_Typeset.jsx` trong Photoshop. Dùng **Mở TXT/DOCX/XLSX** cho một file hoặc **Thư mục bản dịch** cho một nhóm file. Thử trước với vài trang trên bản sao có source, project và đầu ra riêng.
3. Khi resume, giữ cùng thư mục nguồn và đầu ra. Nếu MMT báo cần đối soát, hãy giữ PDF, sidecar và checkpoint cũ. Đối chiếu mapping, nguồn và chỉnh sửa tay trước khi thử phát hành lại trang.
4. Trước khi gửi log hỗ trợ, kiểm tra thông tin nhạy cảm trong `worker.log`, request/response JSON, project, checkout chấm mù, P1 trace và HTML. Các nhánh chẩn đoán đã kiểm có lọc credential. Artifact lịch sử và dữ liệu người dùng vẫn cần rà soát.

Từ checkout phát triển trên macOS hoặc Linux, sau khi cài dependency và Node.js:

```sh
.venv/bin/python -m unittest discover -s tests -q
for test in tests/*.js; do
    node "$test" || exit 1
done
```

Trên máy kiểm thử Apple Silicon, một lượt Python có thể in `OK` rồi chờ ONNX Runtime đóng telemetry. Khi gặp hiện tượng này, chạy lại bằng entry point Python có tên file và gọi `onnxruntime.disable_telemetry_events()` trong riêng tiến trình test trước khi gọi unittest. [Kiểm tra Photoshop native](../validation/photoshop-smoke.md)

## Thay đổi theo giai đoạn

| Giai đoạn | Thay đổi đã ghi nhận |
|---|---|
| Engine 1107 đến UI 1107-ui.5 | Tab tự động và kiểm tra môi trường, Visual OCR, chế độ chạy trọn chương, checkpoint/resume, giám sát worker, bảo vệ nét tranh, overlay clean theo vùng, canh chữ theo lòng bóng và tùy chọn giữ layer khi xuất PDF. |
| Style và cài đặt | Series lettering styles, nhập TypeR, gợi ý layout khi review, profile model theo nền tảng, kiểm checksum và chẩn đoán dependency. |
| WP0–WP3 | Công cụ đánh giá và danh sách held-out (`e95ed6e`), lưu draft và thử lại Integrated Review (`6f5cc14`), xử lý vùng không thoại (`0ae94c7`), QA tên/thuật ngữ và bằng chứng hội thoại (`89717f5`). |
| WP5 và WP4a | Ngân hàng mẫu văn phong và tên đã đối soát (`4c9129b`), Integrated Review về nghĩa, độ tự nhiên và xưng hô, cùng benchmark cập nhật (`501d5cd`). |
| SP0–SP3 | Đo thời gian và tạm dừng an toàn với HTTP 402, giảm OCR và inpaint thừa, gom Visual OCR, tách cửa sổ dịch khỏi batch Photoshop, chuẩn bị JPEG tương thích trước khi dịch xong. Có regression cho lô trộn grayscale/RGB. |
| Clean vùng nền phẳng | Thêm kiểm nét mực và vùng sáng trong bóng trước CTD, giữ viền và vùng cần reviewer xử lý. Patch ink clipping P5 mở rộng có điều kiện theo connected component. |

## Các mốc có số đo hoặc nghiệm thu riêng

| Mốc | Thay đổi và bằng chứng |
|---|---|
| H0, P2-A và P2-B | `a018489`, `c565336`, `4f462b4`. Duyệt nghĩa/lettering có ý định riêng, importer sửa tay theo region và revision, cùng dialog trong Photoshop. Pilot 25 ứng viên chờ editor. |
| P1, P3 và P7 | `050c685`, `ef5e963`, `fcb4570`. Trace theo stage và OCR có provenance. P3 giảm số segment đủ điều kiện Vision từ 142 xuống 31 trên mẫu Vol 35, giữ 6/6 lỗi OCR tác động cao đã biết. P7 mặc định tắt, giới hạn một mục và 128 MiB ảnh đã giải mã, với mức giảm 8,97% ở ranh giới thử đã đo. |
| P4-A | Planner tiếng Việt có phần từ ghép và quy tắc ngắt kế thừa từ Lilybeta với attribution MIT. Parity Python và ES3 đạt 118/118. Native placement đạt 229/230. |
| Translation V4 Phase 1B | [Công cụ chấm mù trong checkout Git](https://github.com/Hitoshi87/multipage-manga-translation/blob/08ce32f14f6e1ef1dc8c68fc208272555f070222/tools/phase1b/README.md) chạy local, hỗ trợ 120 bóng development. Tập xác nhận 116 bóng cần cách ly cho đến sau freeze. |
| RH1 và RH2 | Source bundle theo allowlist và kiểm held-out fail-closed. RH2 có 8/8 wheel reproducibility trên hai venv Apple Silicon, installer Auto trên venv thứ ba, Auto cache 16/16 và CPU fallback. All cache 27/28, thiếu AOT tùy chọn. |
| RH3 Output Integrity | Gate kiểm vùng bắt buộc, mapping, PDF/sidecar, revision và layer trước khi xác nhận. Preview, partial và output stale có trạng thái riêng. |
| Native Export 086 và Vol 34/115 | Viền native trên nhóm giải quyết lỗi Save a Copy −1 tái lập trong hai fixture. 086 có sáu text layer và 115 có ba. Đối chứng 115 tái lập lỗi khi chuyển viền sang trực tiếp trên B003. |
| P5 experimental | Adaptive Mask Refinement thử nghiệm cho từng request `art_draft`. Mặc định tắt. Phục hồi hai trang development, 0/12 trang validation cải thiện, 36/38 vùng còn bị chặn. |
| XLSX và recovery | Bridge native macOS nhận tệp XLSX lẻ và thư mục Unicode. Canary và regression kiểm các đường lọc lỗi provider, checkpoint, HTML, worker log và P1 trace cùng save failure, cancel, mất ACK, stale source và cleanup. Full suite trên máy phát triển đạt 623 Python và 37 script JS. |
| Series Memory offline | Prototype chạy trong RAM, dùng dữ liệu tổng hợp. Bốn test đạt cho tra tên, thuật ngữ và xưng hô có hướng, cutoff theo trang sớm nhất trong nhóm, edition, revision, thu hồi duyệt và xung đột. Bộ dịch production chưa tích hợp prototype. Kết quả hiện đo quy tắc truy xuất trên fixture. |

## Nguồn học hỏi và kế thừa

| Nguồn | Điều đã đưa vào MMT | Phần còn ở mức tham khảo hoặc thử nghiệm |
|---|---|---|
| [Lilybeta](https://github.com/surinatheworld/lilybeta) | P4-A kế thừa có chọn lọc vốn từ ghép và nhóm quy tắc ngắt dòng tiếng Việt từ `vi_words.py`. Giữ attribution MIT trong planner Python và JSX. H0/P2 tự triển khai nguyên lý nhận diện sửa tay theo vùng và revision. | Chưa port `fit_lobe` cho bóng nhiều thùy. Screentone FFT chưa chứng minh lợi ích trên mẫu crop thật đã thử. Ghép lời bằng embedding ở nguồn là đối chiếu cho P8. NLLB và đường xuất PSD raster nằm ngoài phạm vi hiện tại. |
| [MangaT](https://github.com/TaiThanDen/MangaT) | MMT tự triển khai chuẩn bị trang trước và snapshot scan-ahead có giới hạn. Prototype P6 học cách lưu bằng chứng và mốc biết dữ kiện theo series, bổ sung cutoff theo trang, edition và hướng xưng hô. | SQLite Series Memory, truy xuất vào bộ dịch và embedding cho ngữ cảnh truyện còn chờ benchmark. Reference edition thuộc P8. Desktop Reader, thư viện, tiến độ đọc và Chrome companion là tham khảo sản phẩm. Runtime dùng GPL-3.0, phần MMT mô tả ở đây là triển khai riêng. |
| [MangaT Runtime](https://github.com/TaiThanDen/manga-translator-ui) | Tham chiếu thiết kế hàng đợi, phân tách stage và cách khoanh vùng inpaint. MMT có đường crop/tile với context riêng. | P9 còn chờ benchmark gom block/crop và bằng chứng về biên ảnh, nét tranh, thời gian và bộ nhớ. |
| Lilyzono Web và Photoshop | Đối chiếu thao tác nhập bản dịch, chọn font theo vai, dàn chữ theo lòng bóng, tách clean khỏi chữ editable và UX rà soát. MMT có các chức năng tương ứng trong workflow Photoshop. | Pre-scan chương, bộ nhớ nhân vật dựa trên pre-scan, Studio, bridge trình duyệt và model dịch local mới vẫn là hướng nghiên cứu. |
| TypeR | MMT hỗ trợ nhập style lettering để tái dùng định dạng trong Photoshop. | Kiểm font, bounds và thứ tự hiển thị sau khi đổi style theo series hoặc edition. |

Trong mã MangaT đã khảo sát, tra dữ kiện của chính series dựa trên mốc chương. Nhánh embedding đã đọc tìm ví dụ văn phong từ tác phẩm khác. Prototype MMT mới thử tra cứu chính xác trong cùng series và edition. Dữ kiện phải có bằng chứng còn hiệu lực trước khi có thể đưa vào ngữ cảnh.

## Lỗi và điều kiện còn mở

| Hạng mục | Trạng thái hiện tại |
|---|---|
| Vol 27 và RH3 | Phép thử từ bước công bố đầu ra đã tiếp tục đến 187/187 PDF, giữ nguyên hash và ba sửa chữ đã duyệt. Đã thử ngắt Photoshop lúc lưu, mất worker và hết dung lượng trên bộ nhỏ. Cần nghiệm thu thêm lượt chạy mới xuyên suốt các bước và xử lý mất heartbeat. |
| Strict Provider Replay | BLOCKED. Thiếu phản hồi gốc tương ứng với request của draft, Integrated Review và Vision. Stage-boundary replay dùng kết quả dịch đã lưu. |
| Chất lượng clean P5 | 182 còn vệt sáng cần editor đánh giá. 027/B004 có geometry clipping và chưa quy được bước tạo quầng. Các guard ảnh vẫn giữ trường hợp thiếu bằng chứng để sửa tay. |
| Min-size và clean proof | 23 vùng không vừa cỡ tối thiểu và 9 vùng bị safety gate từ chối cần editor xác nhận câu, style, geometry hoặc clean thủ công. |
| P4-B và WP8 | Candidate cache chiều rộng đạt mức giảm trung vị 0,33% trên ba cặp warm, dưới ngưỡng 20%, nên vẫn ở sandbox. Preset font riêng theo series và `char_budget` cần đánh giá tác động tới bounds, chất lượng dịch và cache trước khi đổi. |
| P2 Pilot và V4 | Mốc báo cáo của Pilot 25 ứng viên và Phase 1B 120 bóng vẫn chờ phiếu editor. Chất lượng Draft/Integrated Review chưa có kết luận từ gói chấm này. Adaptive Review và WP4b còn chờ kết quả. |
| Series Memory và Story RAG | Kho SQLite, lịch sử duyệt, provenance, pre-scan và truy xuất theo mốc đã có. Cần đo gán vai trên truyện thật, kiểm lại dữ kiện sau khi sửa OCR và so tắt RAG, exact, E5 với cùng model và prompt. |
| P8 và P9 | P8 cần reference edition có quyền và cặp do editor xác nhận để đo precision, coverage và phút ghép. P9 cần xác định chi phí hoặc lỗi do đường crop/infer, rồi kiểm nét tranh và pixel ngoài mask. |
| Vol 34 lịch sử | Có 10 PDF đã xuất khi còn thiếu nội dung, và 115.jpg thiếu PDF. Qua preflight, 173/181 trang đủ dữ liệu ở stage boundary. Trang 170–177 thiếu 51 vùng dịch. Fix stroke đã qua fixture 115, còn cần đối soát đầu ra production lịch sử nếu thực hiện lại. |
| RAM, swap và recovery | Trên 12 trang chịu tải RAM nền 3,5 GiB, thời gian xuất giảm 5,2 giây và swap ghi giảm 223 MiB. Đỉnh RAM gộp tăng ở bước clean. Cần đo lặp trên cả tập, tách scratch disk và vòng đời model. |
| Hộp thoại Windows và dữ liệu legacy | Windows mới có regression mô phỏng cho bộ lọc và launcher. Output legacy thiếu receipt cần đối soát. Nhánh dọn job mất heartbeat và lưu lỗi giữa PDF, sidecar và checkpoint vẫn cần bằng chứng native đầy đủ. |
| Nền tảng | Fresh dependency install đã kiểm trên Apple Silicon. Fresh model download, macOS hoàn toàn trắng và Photoshop/Windows native chưa được xác minh. |
| Quyền sử dụng | Quyền thương mại và phân phối lại balloon weight vẫn UNRESOLVED. Metadata nguồn, README model card và metadata ONNX có điều khoản mâu thuẫn. Cần xác nhận theo revision cụ thể và kiểm các model, font, dependency theo phạm vi phát hành. |

## Dùng các tính năng V6 trong Photoshop

Mở `Photoshop_Typeset.jsx` bằng **File → Scripts → Browse…** từ thư mục MMT đang sử dụng. Vào **Tự động → Dịch AI / project…** hoặc **Nguồn & nhận diện → Dịch AI / project**, rồi chọn đường dẫn Project JSON. Nên thử trên một bản sao có output riêng.

- **Series Memory · Beta.** Chọn **Series Memory…**, đăng ký series/edition/timeline và tập/chương, rồi lưu profile. Chọn OCR đã đối soát để đề xuất tên, bí danh, vai trò, thuật ngữ, quan hệ hoặc xưng hô có hướng. Editor duyệt, từ chối hoặc thu hồi từng fact. Có kiểm tra SQLite và backup/restore sang tên mới. Chọn tắt trong hộp thoại và lưu profile để quay về luồng mặc định.
- **Tự nối Series Memory qua tập/chương.** Đặt các Project JSON trong cùng thư mục dự án, dùng cùng SQLite, Series ID, edition và timeline. Mỗi project có binding riêng. Trong **Series Memory…**, để trống ô binding tùy chọn rồi bấm **Đăng ký tập/chương**. MMT tìm các binding trong thư mục dự án và thư mục chứa binding hiện tại, rồi nối nguồn từ các trang trước đã có trong SQLite. Dữ kiện đề xuất vẫn chờ editor duyệt trước khi dùng để dịch. Nếu vừa bổ sung nguồn vào tập trước, đăng ký lại tập đang làm để cập nhật.
- **Pre-scan nhân vật qua chương.** Mở **Pre-scan nhân vật…** để rà từng nhóm 12 trang đã xác nhận OCR. Dấu hiệu như nhãn người nói và lời gọi tên chỉ sinh ứng viên. Chọn câu, kiểm ảnh/OCR và xác nhận hai vai. Vai không rõ có thể để trống.
- **Story RAG · Beta, mặc định tắt.** Chọn **Theo tên và cụm từ** hoặc bật thêm **E5 offline** trong **Series Memory…**, sau đó bấm **Bật cho lượt mới**, lưu profile và tạo lượt mới. Để tạo bối cảnh, chọn OCR đã xác nhận và đề xuất `scene`, `event` hoặc `chapter_summary`. Điền ID nhân vật hoặc cụm từ gợi nhắc ở phần ID/đối tượng, thêm các trang hỗ trợ qua **Thêm nguồn cho fact truyện** rồi duyệt fact. Tóm tắt chương cần ít nhất hai trang cùng chương. Draft chỉ nhận fact đã duyệt, còn đúng revision, đúng phạm vi và biết được trước trang đầu nhóm. Xem **Story RAG và bằng chứng** trong **Xem context nhóm**. Khi E5 thiếu hoặc lỗi, bộ truy xuất quay về đối chiếu chính xác. Tắt Story RAG rồi lưu profile để dừng truy xuất bối cảnh truyện và tiếp tục dùng tên, thuật ngữ và xưng hô đã duyệt.
- **Context Inspector.** Tạo lượt mới, mở **Xem context nhóm** và chọn nhóm. Hộp thoại hiển thị system prompt, nội dung Draft, nguồn Memory và giới hạn ký tự. Với nhóm đã dịch, hộp thoại tái dựng từ dữ liệu hiện tại. **Gợi ý thuật ngữ E5** chỉ hiển thị đề xuất cho câu đầu nhóm, từ các thuật ngữ đủ điều kiện theo timeline.
- **Reference Edition · Beta.** Mở **Đối chiếu bản tham chiếu…**. Chọn project tham chiếu có quyền, tên hai edition và cặp trang. Tạo ghép vùng từ OCR, bật thêm điểm E5 nếu cache đã có. Xem ảnh và kiểm từng cặp, rồi xuất biên nhận JSON mới. Đây là review ứng viên riêng, bản dịch hiện có vẫn do editor quản lý trong project. Cần xác định volume để kiểm tra held-out. Nhập TXT/DOCX/XLSX vẫn dùng chức năng nhập bản dịch riêng.
- **Local/Hybrid · Beta.** Chọn **Local**, nhập URL dạng `http://127.0.0.1:8080/v1` và model ID do server cung cấp, bấm **Kiểm tra model local**, rồi lưu profile. SSE là tùy chọn. **Hybrid** sử dụng Cloud nếu đã bật riêng quyền fallback và model local không khả dụng ở bước probe. Khi yêu cầu đã gửi đến local, lỗi trả về nhóm để xử lý. Local/Hybrid hiện dùng đường text-only. Chất lượng model dịch JA→VI trên M4 vẫn **MODEL_REQUIRED**.
- **Dàn theo thùy xếp dọc · Thử nghiệm, mặc định tắt.** Bật trong **3. Typeset & xuất** rồi lưu bản lettering có đúng hai hoặc ba đoạn xuống dòng theo thứ tự đọc. Tool thử đặt mỗi đoạn vào một thùy trên cùng layer chữ chỉnh sửa được. Bóng thiếu eo rõ, bị giới hạn vùng an toàn, gán số dòng cố định hoặc không vượt kiểm tra biên chữ dùng cách dàn hiện có.
- **Native export và replay.** PSD/PDF đã save/reopen trên một trang tổng hợp với chữ native editable. Lỗi `-1712` của Apple Events có kiểm thử regression riêng, vẫn cần tái lập native qua supervisor. Strict Provider Replay lịch sử **BLOCKED**. P5 và scan-ahead P7 giữ mặc định tắt.
- **Review ngoại tuyến.** `python -m scripts.prepare_rc_editor_demo <thư-mục-mới>` tạo bộ development nguyên bản, còn `python -m tools.rc_editor <thư-mục> --help` liệt kê các lệnh kiểm thử và ghi quyết định có revision. Dữ liệu nguồn và quyết định editor giữ bên ngoài source ZIP.

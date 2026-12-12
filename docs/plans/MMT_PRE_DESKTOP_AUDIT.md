# MMT V6 trước khi tách app desktop

Rà soát ngày 12/12/2026 trên nhánh `codex/mmt-current`, gồm phần đang phát triển sau `74c91bb`. Bộ xuất đôi có thể dùng làm đối chứng cho app. Việc ưu tiên tiếp theo là tách hàm dựng trang, kiểm khả năng di chuyển project và thử khôi phục dưới sự điều khiển của supervisor.

## Kết quả mới trên bản sao Vol 27

Hai lần chạy Photoshop 2025 trên macOS Apple Silicon dùng 12 trang, cùng bản dịch đã lưu, cùng font, engine `art_draft` và worker CPU. Lượt A đã có biên nhận từng file, lấy mapping và kiểm đầu ra bằng hai yêu cầu. Lượt B gộp hai yêu cầu, lưu thêm cảnh báo clean và dàn chữ. Cả hai dùng bộ chạy thử trích các hàm thực của MMT. Phép đo bắt đầu khi gọi bộ chạy, gồm clean, dàn, lưu, mở kiểm và checkpoint. OCR và dịch API đã được thực hiện từ trước.

| Phép đo | A | B |
| --- | ---: | ---: |
| PSD và Photoshop PDF mở kiểm | 12 + 12 | 12 + 12 |
| Type Layer theo ID trong từng định dạng | 66/66 | 66/66 |
| Tổng thời gian | 281,05 giây | 245,77 giây |
| Lấy mapping và kiểm đầu ra trước khi dàn | 8,32 giây | 5,86 giây |
| Worker clean, kể cả chờ phản hồi | 100,23 giây | 79,01 giây |
| Tạo lớp chữ | 76,83 giây | 78,86 giây |
| Ghi PSD / ghi PDF | 8,57 / 21,88 giây | 7,65 / 20,22 giây |
| Mở kiểm PSD / PDF | 1,70 / 2,41 giây | 1,80 / 2,70 giây |
| Đỉnh RSS Photoshop cộng worker, lấy mẫu | 3.407 MiB | 3.322 MiB |
| Swap toàn máy đầu → cuối | 431 → 1.785 MiB | 1.777 → 1.919 MiB |
| Swap ghi toàn máy trong khoảng lấy mẫu | 1.401,4 MiB | 182,4 MiB |

Lượt B ngắn hơn 35,28 giây, tương đương 12,6%. Riêng phần lấy mapping và kiểm đầu ra giảm 2,46 giây. Clean chiếm 21,22 giây trong chênh lệch. Chỉ có một cặp chạy liên tiếp trên cùng phiên Photoshop, với cache và swap ban đầu khác nhau. Bộ đếm swap lượt A bắt đầu sau khi khởi chạy khoảng vài giây. Cần đo lặp để kết luận về tốc độ và RAM. Số đo và cảnh báo (`work/preapp-check-1212/audit.json`) · File của lượt B (`work/dot-2/preapp-dual-final-1212/output/`)

Đã kiểm lại biên nhận hai lần cho mỗi trang của cả hai lượt, đối chiếu hash, ID, kích thước, nội dung chữ và metadata từng vùng. Cả 12 trang qua kiểm file. Riêng cảnh báo sản xuất có 3 trang ổn (002, 008, 026), 9 trang cần nhìn lại và 0 trang có cờ bắt buộc sửa. Mức này chưa bao gồm đánh giá câu dịch hay chấm hình bằng mắt. Một trang có thể thuộc nhiều hàng.

| Cần nhìn lại | Trang và vùng | Cách xử lý |
| --- | --- | --- |
| Chữ sát cỡ nhỏ nhất | 009/B001, B005 · 011/B001 · 015/B003 · 036/B001 · 042/B001, B006, B008 · 086/B004, B006 · 109/B002, B004 | Kiểm dấu và độ dễ đọc ở kích thước phát hành. Thử ngắt dòng trước khi rút câu. |
| Mặt nạ bị cắt ở biên | 015/B003 và 109/B004 | So với ảnh gốc để tìm chữ sót và kiểm đường viền. |
| Nền được AI phục hồi | 023/B001 · 042/B002 · 060/B005, B006 · 086/B002, B003 | Kiểm vệt nền, nét tranh bị nối sai và độ tương phản. |

### Thử ngắt và chạy tiếp

- **Photoshop, trang 008.** Chèn lỗi có kiểm soát ngay sau khi lưu PSD và sau khi mở kiểm cả hai file trước bước công bố. Mỗi lần, thư mục đích còn 0 file thành phẩm và trang trở về `ready`. Chạy tiếp tạo đủ cặp. Đổi chữ tiếng Việt trên bản sao từng định dạng, lưu, đóng và mở lại giữ đúng câu mới và đủ 3/3 lớp chữ. Kết quả native (`work/dot-2/preapp-recovery-1212/verification.json`)
- **Khôi phục từ bộ file thật.** Tái tạo 5 trạng thái đã đưa ra đích từ 0 đến 4 thành phần gồm PDF, PSD và hai sidecar. Cả 5 giữ đúng hash và cảnh báo sau hai lần kiểm. Ca thứ 6 thay một file bằng bản sửa tay giả lập, MMT giữ file đó và báo `attention`. Kết quả khôi phục (`work/dot-2/preapp-dual-final-1212/recovery-008.json`)
- **Giới hạn.** Vẫn cần thử dừng tiến trình khi Photoshop đang ghi dở, hết scratch disk, khởi động lại từ supervisor và đối chiếu hình render. Bản kiểm này bao phủ lỗi tại ranh giới hai lần lưu và các bước công bố.

### Điểm tích hợp cho app

1. `translation_output_preflight` nhận `project`, `page_ids` và `render`. Kiểm trùng tên sau chuẩn hóa và khả năng tạo hard link. Duyệt `recoverable` cả khi chưa thấy file ở đích.
2. `translation_output_inspect` nhận thêm `run_id`, `page_id`, `input`. Đặt `include_mapping=true` và `editable_only=true` để lấy `page` cùng revision trong một lần khóa project. PDF cần `pdfLayers=true`. Trạng thái `attention` yêu cầu đối soát, `incomplete` còn thiếu mapping, `verified` có kết quả, `ready` cho phép dựng trang. Với nguồn thiếu dấu vết JPEG hoặc snapshot, vẫn cần so ảnh tài liệu qua `translation_verify_page`.
3. `translation_output_publish` nhận lại revision, cấu hình và `editable_only=true`, kèm `stage` và `native_verified` theo định dạng do Photoshop trả về. Worker đối chiếu loại kiểm, kích thước, số byte, ID vùng, chữ đã dàn, trạng thái hiển thị và nội dung giữa các sidecar. Biên nhận cũ đọc được ở luồng tương thích. Chế độ yêu cầu layer trả `attention` cho biên nhận thiếu đối chứng.
4. Ghi `translation_output_checkpoint` theo trang. Khi mất checkpoint, lấy `export_review` từ sidecar đã kiểm cùng `review` từ project. Mở PSD để sửa nếu PDF đi kèm là bản phẳng. [Worker](../../manga_ai/translation/output_integrity.py) · [Photoshop](../../Photoshop_Typeset.jsx#L757)

### Dữ liệu và kiểm thử

- 11/11 SQLite tìm thấy trong `work/` và `output/` ở schema v2 đạt `integrity_check` và `foreign_key_check`. Mẫu bao gồm các bản sao benchmark. Dữ kiện mới của Series Memory chờ duyệt, liên kết từ tập trước phụ thuộc đúng bộ, ấn bản, timeline, SQLite và thư mục binding. Cần đo riêng tải truy vấn khi kho lớn.
- Mã nguồn local qua 717 test Python và 37 script JS. ZIP 352 file giải nén qua 710 test Python và 37 script JS. `doctor --profile 1107 --verify-models` đạt. Lượt GitHub Actions trước ở `74c91bb` còn thiếu kết quả macOS do GitHub chưa cấp được runner ARM64.

## Đối chứng ban đầu ngày 11/12/2026

Các phép đo trong phần này dùng mốc `70be106` cùng thay đổi local tại thời điểm đó.

## Các sửa đổi đã kiểm

| Khu vực | Lỗi hoặc chi phí phát hiện | Kết quả sau sửa |
| --- | --- | --- |
| Rà bản dịch | Khi mở báo cáo cũ, tool lấy câu Việt từ lượt dịch cuối trong project. | Báo cáo và hàng đợi đọc đúng lượt của từng trang, kể cả khi có lượt ghi đè trong log. ID lượt cụ thể đã mất cho kết quả trống. Log cũ thiếu ID vẫn dùng được. [Báo cáo](../../manga_ai/report.py) |
| Lưu trạng thái biên tập | File trạng thái JSON hỏng bị coi như danh sách rỗng và có thể bị ghi đè ở lần đánh dấu tiếp. Hai người hoặc hai tiến trình đánh dấu cùng lúc có thể mất mục. | Đọc và cập nhật dưới cùng một khóa, ghi file tạm rồi thay thế nguyên tử. Test mô phỏng lỗi ghi giữ được trạng thái trước đó. Phép thử đồng thời giữ đủ 16/16 mục. [Bộ kiểm báo cáo](../../tests/test_report.py) |
| SQLite Series Memory | Kiểm tra cấu trúc SQLite có thể trả về thành công dù một fact trỏ tới evidence đã mất. Bản backup như vậy cũng có thể được phục hồi. | Nút kiểm tra và đường restore kiểm thêm khóa ngoại. Restore kiểm trong cùng snapshot với lần sao chép. Fixture mất evidence bị từ chối, không tạo DB đích. Database schema v1 vẫn phục hồi sang v2 trên bản sao. [Series Memory](../../manga_ai/translation/series_memory.py) · [Workbench](../../manga_ai/translation/memory_workbench.py) |
| Story RAG | Khi E5 trả ma trận thiếu hàng hoặc chứa NaN, khâu chấm điểm có thể dừng hoặc báo đã dùng semantic thành công. | Ma trận lỗi chuyển về đối sánh chính xác. Test giữ đúng fact của bóng A, không chuyển fact sang bóng B. Benchmark tổng hợp causal exact lấy đúng 4/4 fact, không lấy fact tương lai hoặc khác ấn bản. [Truy xuất](../../manga_ai/translation/story_retrieval.py) |
| Mapping và xác minh nguồn | Xuất riêng một trang vẫn kiểm ngữ cảnh nhóm dịch của các trang khác. JPEG đã được xác minh nguồn còn bị đọc lại để tính cùng SHA-256. | Chỉ xét nhóm có kết quả thuộc trang đang xuất, vẫn kiểm toàn bộ ngữ cảnh của nhóm đó. Dùng lại digest vừa xác minh trong cùng yêu cầu. Test đổi nguồn ở trang trước và thay file JPEG vẫn chặn kết quả cũ. [Mapping](../../manga_ai/translation/service.py) · [Kiểm đầu ra](../../manga_ai/translation/output_integrity.py) |
| Chọn file để biên tập | Khi chọn PSD kèm PDF phẳng, hàng đợi ưu tiên đường dẫn PDF nếu log thiếu thông tin chọn file. | Ở lượt xuất mới và lượt khôi phục có cấu hình đã xác minh, log chỉ định PSD cho trường hợp này. Luồng PDF giữ layer tiếp tục mở PDF. Log lịch sử thiếu thông tin vẫn cần đối soát nếu có cả hai định dạng. [Luồng Photoshop](../../Photoshop_Typeset.jsx) |

## Kiến trúc và quyền sở hữu dữ liệu

| Thành phần hiện tại | Nơi lưu, xử lý | Ranh giới đề xuất trước khi thêm app |
| --- | --- | --- |
| Đọc trang và OCR | Worker Python lưu snapshot, manifest, vùng và revision OCR. Project giữ câu gốc theo segment và quyết định sửa/loại. | Giữ ID trang và vùng qua các bước. Vùng OCR mới đi qua duyệt trước khi dùng làm mặt nạ clean. [Scan](../../manga_ai/volume_scan.py) |
| Dịch và ngữ cảnh | Project JSON schema 1 giữ profile, run, group, câu dịch và duyệt lettering. SQLite Series Memory v2 giữ fact, evidence, lịch sử quyết định và truy xuất. Binding JSON nối nguồn với vị trí trong truyện. Replay SQLite là kho fixture riêng. | Python quản lý ghi project và DB. App gọi cùng RPC như Photoshop. Giữ RAG mặc định tắt, cutoff theo thời điểm, phiên bản OCR và duyệt của editor. Giữ replay tách riêng để kết quả giả lập không đi vào lịch sử dịch thật. [Project](../../manga_ai/translation/service.py) · [Binding](../../manga_ai/translation/series_context.py) · [Replay](../../manga_ai/translation/replay_fixture.py) |
| Clean và dàn chữ | Python trả overlay cả trang hoặc từng vùng. JSX đặt layer clean vào tài liệu, đo font và tạo Type Layer. | Lệnh xuất nhận rõ engine, mapping, clean, font, màu và định dạng. Giữ bản sao render làm đối chứng sau khi tách JSX khỏi hộp thoại. [Clean layer](../../manga_ai/clean_layers.py) · [Dàn chữ và lưu file](../../scripts/core.jsxinc) |
| Xuất, khôi phục và báo cáo | Photoshop mở kiểm từng file. Python kiểm revision, hash, sidecar, công bố theo trang và lưu checkpoint. Supervisor macOS điều khiển phiên và điều chỉnh lô theo áp lực bộ nhớ. | Supervisor quản lý một phiên Photoshop. Khi nhận lại job, kiểm file và biên nhận trước khi xếp lại trang. UI phải hiển thị độc lập kết quả kỹ thuật và các câu còn cần biên tập. [Supervisor](../../manga_ai/photoshop_supervisor.py) · [Publisher](../../manga_ai/translation/output_integrity.py) |

**Quyết định về cơ sở dữ liệu.** Giữ project JSON và SQLite hiện tại cho bản xuất đầu. Project có đường dẫn tới manifest và snapshot, còn binding của Series Memory dùng đường dẫn tương đối. Việc di chuyển thư mục hoặc đổi tên project cần có phép thử riêng. Chỉ đề xuất chuyển thêm dữ liệu sang SQLite sau khi đo riêng thời gian đọc project, ghi JSON và chờ khóa trên project lớn. Mọi thay đổi schema sau này cần có bản sao trước migration và kiểm khôi phục trên dữ liệu v1/v2.

## Số đo ngày 11/12/2026

- **Photoshop 2025, macOS, Vol 27 trang 008.** Dùng ảnh, project và cache trên bản sao. Harness gọi phần clean, build, lưu, mở kiểm và publisher của MMT. Cả PSD và Photoshop PDF đạt 3/3 Type Layer. Đổi một câu có dấu trong mỗi định dạng, lưu vào bản thử khác, đóng và mở lại vẫn đủ ba layer và đúng câu mới. Phép thử này kiểm bộ xuất hiện tại. Kết quả xuất (`work/dot-2/preapp-audit-008/results.json`) · Kết quả sau sửa chữ (`work/dot-2/preapp-audit-008/roundtrip/results.json`)
- **Vol 27, 12 trang.** Đọc lại bộ PDF đã lưu, đối chiếu SHA-256, sidecar và revision với nguồn, mapping và cấu hình xuất gốc. Đủ 12/12 file và 66 vùng. Trên cùng project 187 trang, đo bước tính mapping và revision cho 12 trang, chạy nóng máy một cặp rồi đổi thứ tự trước/sau qua 7 cặp. Trung vị **342,35 → 311,01 ms**, giảm **9,2%** ở riêng bước này. Toàn bộ mapping và revision trùng nhau. Bộ trang này dùng đường kiểm nguồn lịch sử, mức giảm thời gian của nhánh JPEG có provenance chưa đo riêng. Đối chứng 12 trang (`work/dot-2/pressure-layout-report/ket-qua.json`)
- **Dữ liệu SQLite.** Mở chỉ đọc tám file DB Series Memory tìm được trong `work/` và `output/`, gồm bản phát triển, prototype và bản sao benchmark Vol 27/35. Cả tám ở schema v2, có từ 5 đến 10 fact mỗi file, qua `integrity_check` và không có lỗi ở `foreign_key_check`. Mẫu này chưa cho số đo tải của thư viện nhiều bộ truyện.
- **Kiểm hồi quy.** Checkout qua **706 test Python + 37 script JS**. ZIP nguồn dựng từ allowlist 352 file, giải nén vào thư mục tạm và chạy lại thành công **699 test Python + 37 script JS**. Các lượt Python/JS chạy trên macOS. Lệnh `doctor --profile 1107 --verify-models` hoàn tất thành công trên môi trường đang dùng. Chất lượng dịch live và tốc độ xuất cả vol cần benchmark riêng.

## Kế hoạch sửa theo thứ tự ảnh hưởng

| Ưu tiên | Phần việc và lý do | Cách nghiệm thu |
| --- | --- | --- |
| 1 · Độ tin cậy của PSD/PDF | Đã đạt lượt đôi 12 trang và kiểm biên nhận từng file. Còn hai chế độ đơn, font, màu ICC và ảnh render. | Xuất riêng PSD và riêng PDF trên cùng 12 trang. Đối chiếu chữ, hiển thị, vị trí, lớp clean và màu với lượt đôi. Thử PDF phẳng cạnh PSD tốt bằng Photoshop. |
| 2 · Ngắt và chạy tiếp | Đã đạt các ca trang 008 nêu trên. Còn sự cố trong khi ghi, supervisor và scratch. | Dùng phiên Photoshop cô lập, thử mất tiến trình lúc ghi từng định dạng, hết dung lượng và timeout Apple Events. Khởi động lại hai lần, xác minh hash và giữ bản sửa tay. |
| 3 · Kiến trúc và đường dẫn dữ liệu | Tách điểm gọi export-only khỏi `build()` đang phụ thuộc ScriptUI. Dùng lại publisher, định danh vùng và một cơ chế khóa. Kiểm việc mở bản sao project có đường dẫn cũ và binding liên tập. | MMT cũ và entry point mới cùng mở được project cũ, trả cùng mapping, lớp chữ và render. Dời bản sao sang thư mục Unicode, giữ dữ kiện đã duyệt, phát hiện đúng nguồn bị thay đổi. Đo chi phí đọc JSON và số truy vấn SQLite trước khi đặt cache hoặc thêm index. |
| 4 · RAM, swap và thời gian | Đỉnh RAM gộp từng tăng từ 3.084 lên 3.400 MiB ở bước clean trang 042. Mốc 327,7 giây cũ chỉ dành cho 12 PDF dưới tải 3,5 GiB. | Đo cùng điều kiện trên 12 trang, ít nhất ba cặp, tách clean, dàn chữ, ghi PSD, ghi PDF và mở kiểm. Báo peak RSS gộp, swap-out, thời gian đến file đã kiểm, số layer và sai khác ảnh. Xác định trang chậm trước khi port code sang Rust. |
| 5 · Clean và OCR | Đối chứng cũ của Vol 27 còn 36/187 trang cần xử lý clean. OCR Vol 35 còn 22 lỗi/1.518 ký tự ở bộ 13 trang đã đo. | Clean kiểm lại nét tranh cạnh viền và screentone. OCR chấm CER, số tự dạng nhầm như 口/ロ và số vùng bỏ sót trên trang chưa dùng tinh chỉnh. Ghi riêng trang được cứu và lỗi mới phát sinh. |
| 6 · Dàn chữ và ghép vùng | Vol 22 còn 53/199 trang cần rà. 31 trang có bóng không vừa, 25 trang có câu chưa ghép, hai nhóm có giao nhau. Dữ liệu gốc không có vùng kích hoạt dàn nhiều thùy. | Dùng bộ có tác giả chỉ định xuống đoạn theo thùy và một bộ đối chứng giữ nguyên. Đo trang phải sửa, layer bị ẩn/tràn và đủ ID. Giữ tùy chọn tắt mặc định đến khi giảm số trang sửa tay trên truyện thật. |
| 7 · Dịch và Story RAG | Mẫu cũ 10 bóng Vol 35 cho cùng điểm giữa tắt RAG, Exact và E5. QA đã bổ sung trường hợp đón về, trông nom tạm và alias Ajisawa. Vai người nói từ ảnh, tóm tắt tự động và hiệu quả trên mẫu mới còn mở. | Chấm mù trên các cảnh có bằng chứng cần thiết từ tập trước. Giữ OCR, model và prompt cố định. Editor xác nhận độc lập nghĩa, tên, chiều xưng hô và dữ kiện tương lai. Giữ RAG tùy chọn. |
| 8 · Các tính năng thử nghiệm và bộ cài | Reference Edition, đánh giá Phase 1B và clean screentone còn cần editor. P5, P7 tiếp tục tắt mặc định. P9 từng làm tăng sai số screentone. Local/Hybrid cần checkpoint dịch thật. Strict Provider Replay thiếu phản hồi gốc khớp request. | Dùng cặp reference được phép, kiểm split/merge và lưu quyết định riêng. Đo chất lượng model local, RAM và thời gian. Thử cài mới, tải tiếp model, thiếu font và xuất trên Windows. Xác minh quyền phân phối model balloon trước khi đóng gói weights. |

**Mốc bắt đầu code app.** Hoàn tất mục 1–3 trên macOS và lưu số đo đối chứng mục 4 trước khi viết UI Rust/Tauri. Những mục về OCR, dịch và dàn chữ tiếp tục có backlog và bộ đo riêng. Khi người dùng xuất từ mapping có sẵn, app cần hiển thị các cảnh báo này ngay cả lúc file đã qua kiểm layer. [Kế hoạch app desktop](MMT_DESKTOP_EXPORT_PLAN.md)

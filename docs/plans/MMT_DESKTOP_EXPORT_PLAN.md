# Kế hoạch app desktop MMT xuất PSD và Photoshop PDF

Kế hoạch lập ngày 11/12/2026 trên V6.0.0, cập nhật ngày 12/12/2026 trên bản phát triển sau `74c91bb`.

Đã có đối chứng 12 trang xuất đôi, 66 lớp chữ mỗi định dạng và thử ngắt có kiểm soát trên trang 008. Bước kế tiếp là đóng gói đường gọi xuất riêng khỏi ScriptUI, đối chiếu file từ đường gọi đó, thử dời project và kiểm sự cố trong lúc ghi dưới supervisor. [Rà soát và kế hoạch sửa nền MMT](MMT_PRE_DESKTOP_AUDIT.md)

**Kiểm tra đường xuất riêng ngày 13/12/2026.** Trang 008 Vol 27 xuất PSD và Photoshop PDF với ba Type Layer `B002`, `B003` và `B004` trong mỗi file. Dữ liệu chữ và bố cục của từng vùng khớp sidecar của lượt ScriptUI. Sửa chữ trên bản sao của hai file, lưu rồi mở lại giữ nguyên nội dung sửa. Hủy một lượt xuất riêng trước khi công bố và chạy tiếp tạo đủ hai file. Chạy tiếp khi file đã xác minh giữ nguyên hash. Dời bản sao project vào thư mục Unicode giữ nguyên revision, manifest và biên nhận. Phép thử này áp dụng cho một trang. Kiểm nghiệm cả lô và ngắt giữa lúc công bố từng định dạng thuộc đợt 3. [Cách chạy prototype Desktop](../../apps/mmt-desktop/README.md)

## Phạm vi bản đầu

App desktop chạy local, mở project MMT V6 đã có mapping, cho duyệt ảnh và layer clean, rồi xuất **PSD**, **Photoshop PDF giữ layer**, hoặc **cả hai**. Mỗi trang tạo một file cho mỗi định dạng đã chọn. Khi mở lại trong Photoshop, người dùng có thể chọn câu và sửa chữ bằng Type Tool, bật/tắt layer clean riêng và tiếp tục chỉnh trên tài liệu.

Ưu tiên **macOS Apple Silicon** vì bộ giám sát hiện tại đã có đường Apple Events và có mẫu Vol 27 kiểm thử được. Người dùng mở app riêng để làm việc. Bước xuất gọi Photoshop desktop đã cài. Windows là đợt tiếp theo sau khi xác minh cầu nối, font và lưu mở lại file native. Adobe mô tả PSD là định dạng giữ layer và Photoshop PDF là PDF được lưu với tùy chọn giữ khả năng chỉnh sửa. [Định dạng của Adobe](https://helpx.adobe.com/in/photoshop/desktop/save-and-export/export-files-to-different-formats/image-file-formats-supported-in-photoshop.html) · [Lưu Photoshop PDF](https://helpx.adobe.com/uk/photoshop/desktop/save-and-export/save-files/save-as-photoshop-pdf.html)

### Đối chiếu từng phần của MMT V6

| Công đoạn | Đường chạy hiện tại | Việc cần làm trong app |
| --- | --- | --- |
| Nhập trang và OCR | Scan/index tạo ảnh nguồn, manifest, vùng và văn bản Nhật. OCR có bước xét ký tự dễ nhầm. [Volume scan](../../manga_ai/volume_scan.py) · [OCR refinement](../../manga_ai/ocr_refinement.py) | Bản xuất đầu tiên đọc project đã index. UI hiển thị cùng ID vùng cho crop, chữ Nhật và câu Việt. Khi mở rộng sang scan mới, vùng phát hiện thêm đi qua duyệt trước khi clean. |
| Dịch và duyệt | Translation V4 lưu lượt dịch, kết quả QA và lựa chọn của biên tập. Mapping tách câu dịch, chữ hiển thị và danh sách cần rà. Story RAG và pre-scan bật theo lựa chọn. [Service](../../manga_ai/translation/service.py) · [Story RAG](../../manga_ai/translation/story_retrieval.py) | Xuất lại dùng câu đã lưu, hoạt động cả khi thiếu API key. Phần dịch mới giữ provider, prompt, cờ RAG và phiên bản lượt dịch để có thể đối chiếu. |
| Clean và phục hồi nền | Worker trả vùng đã áp dụng, vùng bỏ qua và ảnh overlay. JSX ưu tiên ảnh riêng từng vùng khi có, dùng overlay cả trang khi cần. [Tách lớp clean](../../manga_ai/clean_layers.py) · [Áp lớp](../../Photoshop_Typeset.jsx#L807) | Giữ ảnh gốc và lớp clean tách biệt. Hiện rõ clean theo bóng, overlay cả trang hoặc trang đã clean thủ công. Thiếu ảnh clean cần thiết phải có lý do trong kết quả của trang. |
| Dàn chữ | Repo có planner tiếng Việt. Luồng native đo font trong Photoshop, tạo Type Layer, áp style, kiểm chữ tràn và layer ẩn. Nhiều thùy là tùy chọn thử nghiệm, mặc định tắt. [Planner](../../manga_ai/layout_plan.py) · [Native lettering](../../scripts/core.jsxinc) | Lưu cấu hình font, cỡ, căn, màu và cờ nhiều thùy cùng lượt xuất. Preview trong app có thể dùng crop hoặc ảnh render. Bản mở trong Photoshop là chuẩn để so bố cục. |
| Lưu và mở kiểm | Tab dàn thủ công chọn PSD mặc định. Luồng đơn giản chọn Photoshop PDF giữ layer và cho lưu thêm PSD. Luồng cũ cho phép PSD đi kèm PDF phẳng. Khi đó hàm mở kiểm PDF chỉ so kích thước. [UI thủ công](../../Photoshop_Typeset.jsx#L233) · [UI đơn giản](../../Photoshop_Typeset.jsx#L2826) · [Điểm mở kiểm](../../Photoshop_Typeset.jsx#L984) | App đề xuất mặc định **Photoshop PDF giữ layer** như luồng đơn giản. Cả chế độ PDF và PSD+PDF đều ép `pdfLayers=true`, `previewOnly=false` và kiểm Type Layer trong từng file. Bài test âm cố tình cung cấp PDF phẳng cùng một PSD tốt phải thất bại trên trang có chữ. |
| Phục hồi, sửa tay và phân phối | Worker kiểm revision, hash file và metadata lettering, giữ file sửa tay để đối soát. Supervisor macOS đang khởi động JSX theo luồng chạy cả chương. CI chạy Python và toàn bộ script JS, bản nguồn đóng gói theo allowlist. [Supervisor](../../manga_ai/photoshop_supervisor.py) · [Biên nhận](../../manga_ai/translation/output_integrity.py) · [CI](../../.github/workflows/tests.yml) | Thêm lệnh chỉ xuất. Dùng lại khóa và logic phục hồi. Thêm JSX dùng chung vào allowlist khi tách module. Kèm bài kiểm bộ cài trên máy sạch ở đợt phân phối. |

**Kiểm tra khi lập kế hoạch ban đầu.** Đã chạy cả 37 script JS, 12 test Python về tính toàn vẹn đầu ra và 31 test Python về supervisor, tất cả đều qua. Các test này kiểm code hiện có. Phép sửa chữ, lưu và mở lại bằng Photoshop cho app mới nằm ở đợt 0.

## Kiến trúc và phần dùng lại

```mermaid
flowchart LR
    UI["App Tauri · Duyệt trang và theo dõi"] --> R["Rust · Điều phối lô"]
    R --> P["Worker MMT · Project, OCR, dịch, clean"]
    R --> PS["Cầu nối Photoshop · Dàn chữ, lưu, mở kiểm"]
    P --> PS
    PS -->|"PSD/PDF đã mở kiểm"| G["MMT · Công bố file và checkpoint"]
    G --> UI
```

| Thành phần | Quyết định triển khai |
| --- | --- |
| App desktop | **Tauri 2 + Rust + TypeScript**. Webview hiển thị crop, mapping, tiến độ và lý do trang cần rà. Rust quản lý thư mục, danh sách việc, tiến trình, dừng và tiếp tục. [Kiến trúc Tauri](https://v2.tauri.app/concept/architecture/) |
| Worker MMT | Dùng CLI JSON `--request` / `--response` để làm mẫu đầu tiên. Dùng lại helper daemon của MMT khi đo thấy cần giữ model nóng. Python tiếp tục là nơi ghi project, quyết định mapping hợp lệ và thực hiện OCR, dịch, clean. [CLI](../../manga_ai/cli.py) · [Client worker](../../manga_ai/daemon_client.py) |
| Photoshop | Tách phần dàn/lưu trong `build()` ra điểm gọi dùng chung, có đầu vào rõ cho nguồn, mapping, clean, style và định dạng. Cầu nối macOS dùng lại cơ chế Apple Events, phân lô và phục hồi. `saveCopy()` tạo cả PSD và Photoshop PDF từ cùng một tài liệu đã dàn. `verifyChapterOutput()` mở lại từng file. [Luồng hiện tại](../../Photoshop_Typeset.jsx#L785) · [Bộ xuất](../../scripts/core.jsxinc#L1997) · [Supervisor](../../manga_ai/photoshop_supervisor.py) |
| Biên nhận đầu ra | Dùng lại `translation_output_inspect`, `translation_output_publish` và `translation_output_checkpoint`. Rust đọc trạng thái để hiển thị. MMT giữ quyền công nhận file xuất, hash và revision. [Output integrity](../../manga_ai/translation/output_integrity.py) |

Bước đầu dùng ExtendScript đã qua kiểm chứng. Có thể thử UXP sau bằng một nhánh kỹ thuật riêng để đo lợi ích khi gom lệnh Photoshop. Tài liệu DOM liệt kê lưu PSD, còn đường lưu Photoshop PDF trong UXP cần được kiểm riêng bằng `batchPlay`, gồm tùy chọn giữ layer và mở lại bằng Type Tool. [Adobe về API tài liệu](https://developer.adobe.com/photoshop/uxp/ps_reference/classes/document/) · [Adobe về `batchPlay`](https://developer.adobe.com/photoshop/uxp/ps_reference/media/batchplay/)

## Luồng xuất và dữ liệu

1. **Mở bản sao project.** Chọn thư mục ảnh, lượt dịch đã lưu và các trang cần xuất. Hiện trước tên trang, engine, font/ICC, số vùng bắt buộc, vùng thiếu mapping và vùng chờ clean. Với cơ chế hiện tại, file project của lượt xuất nằm cùng thư mục với đầu ra. Giữ hợp đồng đường dẫn này khi tạo thư mục xuất riêng.
2. **Chốt revision.** Worker lấy danh sách vùng từ `translation_draft_mapping`, so ảnh nguồn với snapshot đã index và xác minh nội dung sẽ dàn. Dùng quy tắc đủ mapping và nhãn bản nháp hiện có của MMT. Trạng thái duyệt nghĩa và duyệt lettering vẫn tách riêng. Worker tính revision từ mapping/hình học được lưu, hash nguồn và cấu hình render. Nếu thêm cache clean ngoài các dữ liệu này, phải đưa chữ ký nội dung của cache vào cấu hình hoặc tính lại clean để tránh dùng nhầm ảnh cũ.
3. **Chuẩn bị trang.** Chạy `run_engine` với engine/version đã chọn. Tái dùng overlay hoặc clean layer đã lưu khi chữ ký nguồn, vùng, clean mapping và engine trùng. App hiển thị crop và lớp clean để người dùng xem trước. Bố cục cuối dùng số đo font thật trong Photoshop.
4. **Dàn rồi xuất.** Photoshop mở đúng bản sao ảnh, đặt các lớp clean và tạo Type Layer theo ID vùng. Ghi PSD, Photoshop PDF hoặc cả hai vào thư mục tạm cùng ổ với đích. Nếu chọn cả hai, dàn một lần rồi lưu hai file từ cùng tài liệu. Trang thiếu font, chữ tràn, clean chưa đủ hoặc mapping thiếu chuyển sang trạng thái cần xử lý.
5. **Mở kiểm rồi công bố.** Đóng bản làm việc trước khi mở file kiểm tra. Đối chiếu số vùng, ID, nội dung, kích thước, hiển thị và loại Type Layer. JSX ghi sidecar `.lettering.json` cho từng file. Sau khi mọi định dạng đã chọn đều mở kiểm thành công, publisher so sidecar với mapping, ghi biên nhận có hash và công bố cả nhóm. Bộ điều phối mới yêu cầu ghi checkpoint sau đó. File đã xác minh được bảo vệ khi chạy lại cùng revision.

Mỗi job có `job_id`, `project_path`, `run_id`, danh sách `page_ids`, đích và cấu hình render. Các ID trang giữ cả phần mở rộng như `008.jpeg` để khớp project. Dạng JSON render dùng lại `version`, `formats`, `pdfLayers`, `engine`, `typography`, `color` và `alreadyClean` từ MMT. Biến tạm của app tách khỏi dữ liệu bản dịch và biên nhận. Khi mở lại app, đọc trạng thái theo kết quả xác minh của MMT.

Luồng trạng thái của trang là **chờ → chuẩn bị → đang xuất → đang mở kiểm → đã xác minh**. Lỗi đưa trang về **cần xử lý** với lý do cụ thể. Dừng có chủ đích tại checkpoint. Sau crash, kiểm biên nhận và đầu ra dở trước khi xếp trang lại. Giữ một tác vụ điều khiển Photoshop tại một thời điểm và dùng thư mục riêng cho từng lượt xuất.

### Hợp đồng giữa app và worker

1. Gọi `translation_output_preflight` với `project`, `page_ids`, `render` và `editable_only=true`. Worker kiểm trùng tên và tạo thử hard link. Chọn nơi xuất riêng cần bản sao project cho lượt đó, còn trỏ được đến manifest và snapshot. Kiểm danh sách `recoverable` trước khi xếp hàng.
2. Gọi `translation_output_inspect` với `project`, `run_id`, `page_id`, `input`, `render`, `include_mapping=true` và `editable_only=true`. Nếu `ready`, dùng `page` và `revision` trả về cùng lần đọc. Nếu `verified`, dùng lại nhóm file đã kiểm cùng `export_review`. Nếu `incomplete` hoặc `attention`, hiển thị trang và lý do. Đổi từ PDF sang PSD+PDF làm đổi revision, cần chọn lượt xuất mới để bảo vệ file cũ.
3. Cầu nối nhận đường dẫn request, chuẩn bị bản sao nguồn, dàn, ghi stage cùng đích, đóng bản làm việc và mở kiểm từng file. Giữ tài liệu nguồn do job mở làm tài liệu active cho `verifyChapterOutput`. Dọn đúng tài liệu job sở hữu kể cả khi lỗi. Tôn trọng khóa phiên và tài liệu người dùng đang sửa khi cần khởi động lại Photoshop.
4. Gửi `translation_output_publish` cùng cấu hình và `editable_only=true`, kèm `stage`, `revision` và `native_verified` là đối tượng theo định dạng. Mỗi giá trị do `verifyChapterOutput` trả về gồm `editable`, `width`, `height`, `bytes` và `layers` theo mã vùng. Ghi `translation_output_checkpoint` sau khi nhận `verified`. Sau khi mất phản hồi, gọi inspect trước khi thử xuất lại.
5. Hiện riêng **file đã kiểm layer** và **nội dung cần biên tập**. Một lượt draft đủ mapping vẫn có thể có cảnh báo QA. Trang không có thoại có thể có danh sách layer chữ rỗng hợp lệ. Kiểm trường hợp này và trường hợp có vùng bắt buộc nhưng thiếu câu bằng hai fixture khác nhau.

## Thứ tự code

| Đợt | Hạng mục code | Điều kiện nghiệm thu |
| --- | --- | --- |
| 0 · Thử đường xuất | Dựng một lệnh thử local nhận project đã duyệt và một trang. Dùng adapter JSX nhỏ với đúng planner, style và publisher hiện tại. Đo thời gian mở ảnh, clean, dàn, ghi từng file và mở lại. | Trang Vol 27 `008` xuất cả PSD/PDF. Mỗi file mở lại đúng 3 Type Layer, có thể đổi một chữ thành câu khác rồi lưu và mở lại bản thử. |
| 1 · Tách cầu nối khi đã thử đạt | Đưa phần dùng chung sang `scripts/chapter_export.jsxinc`. Luồng MMT hiện tại và `scripts/desktop_export.jsx` cùng gọi entry point này. Tạo adapter export-only và dùng lại phần khởi động, kiểm trạng thái và giới hạn RAM của supervisor. | Cùng trang, font và mapping cho kết quả dàn tương đương ở hai đường gọi. Thử lại với font thiếu, layer ẩn, nền grayscale/RGB/CMYK theo cấu hình, đường dẫn Unicode và lỗi ghi file. |
| 2 · App Rust/Tauri | Tạo `apps/mmt-desktop/`. Viết các lệnh `open_project`, `preflight_export`, `start_export`, `cancel_export`, `resume_export` và `read_export_status`. Giao diện gồm chọn project, danh sách trang có crop, mục cần sửa và kết quả mỗi định dạng. | Mở app, chọn trang, xuất và mở file kết quả trực tiếp. Tắt/mở app giữa lượt vẫn đọc lại trạng thái. Thử mở hai tác vụ cùng lúc, thoát/cancel và mất nguồn. |
| 3 · Nghiệm thu cả lô | Tích hợp biên nhận, benchmark theo stage và phục hồi crash. Sau khi có số đo mới, thử tái sử dụng overlay, khởi tạo Photoshop một lần theo lô và giảm các phép đo chữ lặp trên cùng tài liệu. | Xuất trên bản sao 12 trang Vol 27 (002, 008, 009, 011, 015, 023, 026, 036, 042, 060, 086, 109) ở ba chế độ, giữ đủ layer trong từng định dạng. Việc giảm thời gian được xác nhận qua các lượt chạy lặp với cùng máy, ảnh, font, định dạng và điều kiện RAM. |
| 4 · Mở rộng workflow | Thêm sửa và duyệt mapping trong app, rồi gọi OCR/dịch/clean từ worker MMT cho project mới. Đóng gói ứng dụng và runtime theo nền tảng sau khi vòng xuất ổn định. | Một project mới hoàn thành từ nguồn đến PSD/PDF. Kiểm riêng bộ cài, model và quyền điều khiển Photoshop. |

MVP là các đợt 0–3. Ước tính **8–12 ngày làm việc** cho một người đã quen với repo, gồm sửa lỗi cầu nối và nghiệm thu native trên macOS. Đây là ước tính sơ bộ, nhất là cho khác biệt phiên bản Photoshop và các ca font.

Các file đề xuất cho phần code mới

```text
apps/mmt-desktop/
  src/                     Giao diện project, rà trang và hàng đợi
  src-tauri/src/
    main.rs                Đăng ký lệnh ứng dụng
    export_job.rs          Xếp lô, dừng, tiếp tục và đọc trạng thái
    mmt_worker.rs          Gọi worker JSON hiện có
    photoshop.rs           Gọi cầu nối theo nền tảng
scripts/
  chapter_export.jsxinc    Phần dàn chữ, lưu và mở kiểm dùng chung
  desktop_export.jsx       Đọc yêu cầu export-only
```

MVP dùng bộ cài MMT và `.venv` hiện có. Khi đóng gói worker dạng tiến trình đi kèm app, Tauri có hỗ trợ `externalBin` theo nền tảng. Chỉ truyền cho cầu nối đường dẫn đã kiểm tra và lệnh cố định. Giữ khóa tiến trình, xác thực loopback của worker và lọc log hiện có. Việc gửi ảnh/ngữ cảnh đến API vẫn theo cấu hình đã chọn của project. [Tài liệu đóng gói tiến trình của Tauri](https://v2.tauri.app/develop/sidecar/)

## Bộ kiểm và tiêu chí đạt

| Bài kiểm | Kết quả cần thấy |
| --- | --- |
| PSD-only, PDF-only và PSD+PDF | Cùng 12 trang Vol 27, đủ **66/66 layer chữ trong mỗi định dạng được chọn**. Ở chế độ cả hai, đủ **24 file** và 66 layer ở bên PSD lẫn bên PDF. Kiểm cả file có layer clean theo vùng. |
| Dàn chữ và ảnh | Nội dung, dấu tiếng Việt, thứ tự, font, căn dòng, màu/ICC và vị trí mở lại đạt đối chứng. Với bố cục giữ nguyên, so ảnh render và metadata cùng cấu hình. Với thuật toán mới, kiểm pixel chữ ngoài contour, vệt chữ gốc, nét tranh và số trang cần can thiệp tay. |
| Lỗi và phục hồi | Thử ngắt khi ghi PSD, giữa PSD và PDF, sau cả hai file nhưng trước sidecar/checkpoint, và hết dung lượng. Lặp tiếp tục hai lần. File đã xác minh giữ nguyên hash. Sửa tay đã lưu cần được phát hiện và giữ khi hash đổi. |
| Mapping và nhiều thùy | Trang thiếu vùng hoặc trùng ID dừng ở trạng thái cần rà. Vol 22 dùng để kiểm hồi quy với mapping đã lưu, gồm 199 PDF, 1.177 layer chữ và 53 trang cần xử lý; dùng thêm mẫu có ngắt đoạn đúng thùy để đo cải thiện thực tế. |
| Tốc độ và RAM | Chạy ít nhất ba cặp đối chứng trên cùng máy và bộ trang. Tách thời gian clean, mở trang, dàn chữ, ghi từng định dạng và mở kiểm. Ghi RSS của Photoshop lẫn worker, swap-out và trang chậm. Mẫu cũ **327,7 giây/12 PDF** dành cho PDF-only dưới tải RAM. Mốc tham khảo PSD+PDF trên bộ chạy thử MMT là **245,77 giây/12 trang** sau khi gộp lần đọc mapping. |

Kiểm thử Rust giúp xác minh hàng đợi, hủy, trạng thái và phục hồi với adapter giả. Chữ còn sửa được, hình dàn và khả năng lưu lại sau khi chỉnh cần được kiểm trên Photoshop thật.

## Nhánh app xuất trên máy chưa cài Photoshop

Đây là mốc độc lập hoàn toàn ở **máy xuất**. Dùng một máy có Photoshop làm nơi nghiệm thu file. Có thể bắt đầu thử ngay sau đợt 0, khi đã có cặp file native và bản render chuẩn để so. Dự toán 8–12 ngày ở trên chỉ áp dụng cho app macOS dùng Photoshop để xuất.

| Bước | Sản phẩm cần viết | Quyết định sau phép thử |
| --- | --- | --- |
| A · Đóng băng dữ liệu một trang | Trên bản sao trang 008, ghi ảnh nền, overlay với tọa độ, thứ tự nhóm/layer, ID vùng, chuỗi Unicode, thông số đoạn, font PostScript, cỡ chữ, DPI và ICC từ mẫu native. Thêm một fixture có dấu tiếng Việt và ngắt dòng chủ đích. | Hai bộ xuất phải dùng được cùng dữ liệu. Đặt phần đo font/ngắt dòng cần thay thế ở máy xuất vào danh sách công việc riêng. |
| B · Writer PSD | Thử một thư viện ghi PSD hỗ trợ **ghi text layer** hoặc triển khai giới hạn các bản ghi cần cho fixture. Ghi ảnh composite, layer clean và dữ liệu chữ/đoạn. Xuất trên máy không khởi chạy Photoshop. Đặc tả PSD mô tả cấu trúc layer và dữ liệu bổ sung cho Type Tool. [Đặc tả PSD của Adobe](https://www.adobe.com/devnet-apps/photoshop/fileformatashtml/) | Mở bằng Photoshop, đổi chữ có dấu ở một bóng, lưu, đóng và mở lại. Kiểm lớp clean, line break, font, vị trí, màu và ảnh composite. Nếu chỉ PSD đạt thì chỉ công bố hỗ trợ PSD ở backend này. |
| C · Writer Photoshop PDF | Thử riêng cách ghi PDF giữ được dữ liệu chỉnh sửa của Photoshop, với cùng mẫu và bản PDF native làm đối chứng. Kiểm cả hình render trong PDF reader lẫn Type Layer và khả năng sửa/lưu lại trong Photoshop. [Cách Adobe lưu Photoshop PDF](https://helpx.adobe.com/photoshop/desktop/save-and-export/save-files/save-as-photoshop-pdf.html) | Nếu PDF chỉ mở thành ảnh hoặc mất chữ sau khi lưu, giữ cầu nối Photoshop cho PDF. Chỉ mở chế độ xuất hoàn toàn độc lập cho cả hai định dạng sau khi cả hai vượt kiểm native trên bộ 12 trang. |
| D · Tích hợp backend đạt | Rust chọn bộ xuất theo năng lực đã nghiệm thu của phiên bản. Tách biên nhận “writer đã ghi” và “Photoshop đã mở kiểm”. Thiết kế đường nhận kết quả kiểm từ máy Photoshop cho nhóm file cần xác minh native. | Không tự điền `native_verified` cho file chưa mở kiểm. Benchmark thời gian xuất và thời gian đến khi cả lô được xác minh, báo riêng từng số. |

## Sau MVP

- **Tốc độ và bộ nhớ.** Dùng số đo để chọn tối ưu khu vực clean, cache hoặc khâu điều khiển Photoshop. Nếu có đoạn xử lý pixel thuần là nút thắt, thử chuyển riêng đoạn đó sang Rust và kiểm tương đương đầu ra.
- **Chất lượng dịch.** Giữ backlog riêng cho OCR còn sót, người nói/người nghe và Story RAG. Dùng cùng model, prompt và OCR khi đối chứng chất lượng.

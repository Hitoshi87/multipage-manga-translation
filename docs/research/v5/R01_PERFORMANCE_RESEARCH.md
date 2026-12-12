# R01 — Hiệu năng trên The Chef Vol 35+

**Ưu tiên thử nghiệm:** chồng thời gian quét snapshot grayscale với thời gian chờ dịch, sau đó đo riêng bridge, dàn chữ và lưu PDF. Hai phép thử này nhắm vào đường chạy thực tế của Vol 35 và có đối chứng giữ nguyên pixel, bản dịch và layer. Cache theo vùng chủ yếu phục vụ lượt sửa lại. Crop thích ứng chỉ nên thử trên trang thực sự cần inpaint.

## Baseline và phạm vi số đo

MMT local `main@3ea1760`, Mac mini Apple M4, 16 GB. Đã đối chiếu SP1 `0d1a1c4`, SP2 `a68a9c5`, SP3 `2846331` và clean `ca2f667`. SP1 đã giới hạn mask theo vùng, tái dùng bằng chứng OCR và quản lý session theo stage. SP2 tách cửa sổ dịch khỏi lô xuất. SP3 đã có một worker chuẩn bị JPEG RGB tương thích. Vol 35 có **182/183 JPEG mode L**. P00 thấy đọc trực tiếp ảnh L làm đổi box, quyết định clean và OCR. Đối chứng của R01 vì thế là snapshot RGB do Photoshop sinh ra. [Baseline và audit](MMT_BASELINE.md) · [Nguồn theo commit và giấy phép](RESEARCH_INDEX.md).

| Bằng chứng | Phạm vi và ý nghĩa |
|---|---|
| 1.753,2 s tới checkpoint cuối | Lượt production tại `2846331` dừng ở cursor 28, có 27 PDF và một trang lỗi. Tổng trên 27 trang đã xuất gồm scan 413,79 s, Baberu 87,36 s, clean 181,16 s và dàn chữ + lưu 230,74 s. Draft + review của 10 nhóm là 428,94 s. Các bộ đếm khác mẫu và có thể chồng thời gian. |
| **8 trang / 141,63 s clean** | R01 lọc `pages[status=draft]` theo `art_inpaint_review` khác rỗng rồi cộng `timings.pages[page].clean`. Tám trang có 13 vùng mang cờ và chiếm 78,2% thời gian clean. 19 trang còn lại dùng 39,53 s. Timer gồm toàn bộ clean. Replay sau `ca2f667` trên 6 trang giảm trung bình từ 8,08 xuống 5,93 s, nên cần đo lại tỷ lệ trên baseline mới. |
| Photoshop và bộ nhớ | Cùng lượt production ghi peak RSS Photoshop 2.012.224 KiB, bộ nhớ hệ thống trống thấp nhất 35%, 4 lần recycle tổng 16,48 s. Đây là quan sát ở lịch chạy hiện tại, chưa đo được đỉnh khi hai stage tranh bộ nhớ. |

Nguồn tái lập cục bộ gồm `draft_run_e339e6a4774e4aa4983cebc3a760b17e.json` và `project_e1732ead21249f9f.json` trong thư mục đầu ra Vol 35. Bộ đọc checkpoint (`work/vol35-main-2846331.0rbErv/measure_vol35.py`) · Supervisor (`work/vol35-main-2846331.0rbErv/supervisor/supervisor_status.json`) · Clean replay (`work/vol35-clean-coverage/AUDIT.md`).

## 1. Pipeline theo cửa sổ dịch — Adapt

**Nguồn.** Runtime GPL-3.0 `aded1be`, `manga_translator/utils/concurrent_pipeline.py:242 _detection_ocr_thread`, `:425 _translation_async`, `:624 _inpaint_async`, `:813 _render_async`. Đây là các stage có mã thực thi trong runtime prototype. MMT đã có `worker_daemon.py:219 with_scan_ahead`, `translation/autopilot.py:149` kích hoạt ở nhóm cuối, `volume_scan.py:79 stage` cách ly project và `:126 publish` kiểm tra nguồn dưới khóa. Khoảng trống trên Vol 35 là đưa **snapshot Photoshop** vào hàng đợi đó.

**Thiết kế thử trên M4.** Trước RPC dịch đồng bộ, Photoshop tạo snapshot cho lô kế tiếp vào thư mục tạm, kèm digest nguồn, pixel và cấu hình chuyển màu. OCR dùng snapshot này trong khi API xử lý nhóm hiện tại. Tính cả thời gian mở, chuyển màu và ghi snapshot vào phương án B. Thử chồng clean của trang đã chốt với export trang trước ở biến thể riêng sau khi đo được phương án đầu. Mapping, profile, trạng thái ẩn/hiện và revision phải được đóng băng trước khi clean. CPU, ổ đĩa và RAM có thể tranh chấp với Photoshop.

**Sơ đồ thứ tự và quyền ghi** · Đây là luồng đề xuất. Mỗi mũi tên ngang biểu thị phụ thuộc, các dòng có thể chạy chồng khi đã có đầu vào.

```text
Photoshop (1 chủ)   snapshot N+1 ───────────────────────► dàn/lưu N−1 ─► xác minh PDF + layer
Worker chuẩn bị     snapshot N+1 ─► OCR/Baberu N+1 ────► kết quả riêng chờ publish
Dịch (theo thứ tự)  memory đã chốt <N ─► draft N ─► review N ─► chốt N ─► dựng payload N+1
Worker clean        mapping N đã chốt ─► clean N ───────► overlay N chờ Photoshop
Điều phối ghi       kiểm tra digest + revision dưới khóa ─► publish đúng ordinal ─► checkpoint
```

Một tác nhân sở hữu project sống. Chỉ thêm kết quả OCR vào project sau khi nhóm trước hoàn tất và nguồn còn khớp. Với Memory, tái kiểm tra cả revision của context và trạng thái bản dịch trước khi dùng kết quả. `translation/continuity.py:26 dialogue_memory`, `:65 memory_is_current`. Khi lỗi 402, hủy hoặc nguồn đổi, ngừng nhận việc, join worker và bỏ kết quả tạm lỗi thời. Chỉ đánh dấu trang xuất xong sau khi file và sidecar hợp lệ. Khi khởi động lại, đối chiếu output với checkpoint để xử lý trường hợp crash giữa lưu và ghi checkpoint.

**Lợi ích có thể đạt.** R01 ghép năm cửa sổ 004–007 đến 020–023 với bốn trang tiếp theo. Thời gian draft + review của **nhóm cuối** từng cửa sổ là 19,07 / 30,64 / 17,92 / 25,27 / 66,85 s. Scan + Baberu của cửa sổ sau tương ứng 61,76 / 85,08 / 91,79 / 97,90 / 53,79 s. Tổng các giá trị nhỏ hơn theo từng cặp là **146,7 s**. Đây là trần lý tưởng cho năm cặp theo các timer đã có. Snapshot đồng bộ, khởi tạo worker, trang nặng và thời gian chờ publish đều làm giảm phần thu được.

**Tiêu chí đề xuất.** Replay cùng độ trễ API, yêu cầu wall time giảm ít nhất 5% trên tập thử, payload từng nhóm và thứ tự Memory trùng đối chứng. Thử hủy, đổi source và crash giữa hai lần ghi. Resume phải khôi phục đúng từng trang, giữ nguyên sửa tay và loại mọi artifact sai revision.

## 2. Hàng đợi giới hạn theo bộ nhớ — Adapt

Runtime `aded1be`, `concurrent_pipeline.py:47 __init__` giới hạn hàng đợi dịch theo batch, còn hàng inpaint/render tại dòng 68–69 có thể tăng tự do. MangaT `918c65f`, `runtime/desktop_qt_ui/editor/core/async_job_manager.py:109 cancel_all` và `:119 _drain_loop` cung cấp mẫu thu hồi công việc. Cả hai đường runtime theo GPL-3.0. MMT có giới hạn RSS daemon 2,2 GiB tại `manga_ai/worker_daemon.py:52`, xử lý áp lực bộ nhớ tại `:189 after_dispatch` và giảm batch ở `photoshop_supervisor.py:431`. Giới hạn số trang chưa mô tả dung lượng của snapshot, tensor và overlay đang chờ.

**Thử trên M4 16 GB.** Đưa đường dẫn artifact và digest vào queue, đặt giới hạn cả số mục lẫn tổng byte ước tính trước khi giải mã. Một trang 3.000×4.320 cần khoảng 37 MiB cho một buffer RGB8 hoặc 49 MiB cho RGBA8, chưa tính model và bản sao. Khởi đầu với một mục chờ và một tác vụ tính toán nặng. Khi pressure tăng, ngưng prefetch, giải phóng scratch đã tiêu thụ và cho việc đang lưu PDF hoàn tất. Đo riêng RSS từng process, memory pressure, swap tăng thêm và byte đĩa tạm. Cộng RSS CPU/GPU có thể đếm trùng bộ nhớ chia sẻ.

**Lợi ích và nghiệm thu.** Mục tiêu là giữ phần overlap ở mục 1 qua các trang nặng. Lợi ích độc lập chưa đo được. Queue nhỏ có thể làm GPU/CPU nhàn, queue lớn làm tăng swap và thời gian dọn. So lịch tuần tự, queue 1 và queue 2 trên cùng chuỗi. Chọn mức thấp nhất cho wall time tốt trong sai số giữa các lượt, không OOM, không thêm crash hoặc mất checkpoint, p95 thời gian export tăng tối đa 5% và không phát sinh swap kéo dài so với đối chứng.

## 3. Cache theo dependency và vẽ lại vùng thay đổi — Adapt

**Nguồn.** Lilybeta MIT `3f75b9b`, `app/core/semantic_review.py:87 _signature` ghim ảnh, dòng, box và context trang, `:98 current_review` loại review hết hiệu lực. MangaT GPL-3.0 `918c65f`, `runtime/desktop_qt_ui/editor/render_coordinator.py:18 invalidate_document` và `:34 insert_region` cập nhật cache khi revision hoặc chỉ số vùng đổi. Lilybeta `app/core/psd_export.py:29 clean_layer` có thể tính phần redraw so với nền tham chiếu.

MMT có cache draft theo profile/system/payload tại `manga_ai/translation/service.py:882`, kiểm tra `same_source` tại dòng 72 và đã sửa riêng một layer bằng `Photoshop_Typeset.jsx:1355 reviewRelayout`. Còn thiếu bằng chứng về tỷ lệ tái sử dụng khi sửa hỗn hợp OCR, clean và lettering. Cần lập danh sách phụ thuộc trước khi cache thêm.

| Thay đổi | Phạm vi phải tính lại |
|---|---|
| Font hoặc xuống dòng của một bubble | Layout vùng, layer liên quan và PDF trang. Nếu dùng giới hạn cỡ chữ theo trung vị trang, tính lại giới hạn và các vùng bị tác động. |
| Đổi OCR hoặc thứ tự đọc | Segment và nhóm dùng nó làm target/context, draft/review và mapping phụ thuộc, sau đó kiểm tra lại các nhóm sau. |
| Mask hoặc geometry | Clean vùng và vùng giao nhau theo biên context, composite/z-order và layer liên quan. Đổi ảnh, profile màu hoặc model thì loại cache tương ứng cả trang. |

Trên M4, lưu patch theo stable ID, digest ảnh, mask, revision, cấu hình và phiên bản engine. Hash ảnh một lần cho mỗi lượt kiểm chứng để tránh đọc lại cả trang theo từng vùng. Chi phí gồm I/O, metadata, kiểm tra giao nhau và lưu lại cả PDF. **Giả thuyết:** lượt sửa một vùng sẽ tránh phần lớn thời gian OCR/clean không phụ thuộc. Lượt chạy mới có thể chậm hơn. Thử sửa font, OCR, mask chồng lấn, đổi thứ tự và cập nhật khi worker đang chạy. Yêu cầu giảm ít nhất 20% wall time lượt sửa, cache cũ bị từ chối trong tất cả ca đổi khóa, pixel ngoài vùng ảnh hưởng và layer sửa tay giữ nguyên, kết quả bằng tính lại đầy đủ.

## 4. Inpaint theo block và độ phân giải thích ứng — Benchmark

Runtime GPL-3.0 `aded1be`, `manga_translator/inpainting/ballon_fill.py:262 inpaint_regions_per_block` gom thành phần mask theo vùng chữ, mở crop khoảng 2× và ghi lại pixel chịu mask. Lilybeta MIT `3f75b9b`, `app/core/inpaint_util.py:8 square_around` lấy context 2,2×, `:28 blend_back` feather mép. MMT đã inpaint cục bộ tại `manga_ai/clean_refinement.py:185 local_inpaint`, gom glyph bằng dilation 49 px, chia lõi 512 px, thêm context 96 px và chỉ ghi trong mask. Giữ nguyên các bảo vệ này khi lập đối chứng.

Thử **một biến mỗi lần** trên tám trang mang cờ và hai trang nền phẳng. B1 đổi cách nhóm theo vùng chữ để giảm số crop thừa. B2 chỉ giảm độ phân giải cho crop lớn, ít texture, sau đó ánh xạ về grid gốc. Giữ 1:1 với screentone và đường viền mảnh. Rủi ro là mất pha tram, đường nối giữa crop và chữ sót. Trên M4, crop nhỏ giảm số pixel float nhưng nhân số lần gọi model có thể tăng overhead. Đo số crop, tổng diện tích sau padding, thời gian infer, peak RSS và toàn bộ clean. **Ngưỡng đề xuất:** clean nhanh hơn ít nhất 10% trên nhóm có inpaint, sai khác ngoài mask bằng 0, kiểm tra mù từng vùng không tăng lỗi trên viền, tram, đầu nhân vật hoặc visibility. Điều khoản model đang dùng kiểm tra riêng tại [models/NOTICE.md](../../../models/NOTICE.md).

## 5. MAGI CPU và Apple Silicon — Benchmark

**Ưu tiên đo số lần tải lạnh trong worker thật.** `manga_ai/magi_layout.py:59 model` nạp riêng detector, đặt hai luồng CPU và cache model. `:98 panels` gồm tiền xử lý, transformer, lọc và sắp thứ tự panel. MAGI thuộc scan cache tại `worker_daemon.py:25`, có thể bị giải phóng khi đổi stage hoặc thiếu bộ nhớ. Runtime GPL-3.0 `aded1be` chọn MPS khi khả dụng cho detector khác tại `manga_translator/detection/yolo_obb.py:86`. MMT có `hardware.py:59 get_torch_device`. Khả năng chọn thiết bị cần được kiểm tra trên chính đường MAGI. Weight MAGI có điều kiện nghiên cứu/phi thương mại theo [model notice](../../../models/NOTICE.md). [MPS của PyTorch trên Mac](https://developer.apple.com/metal/pytorch/).

**Đo mới R01, offline trên M4 16 GB.** PyTorch 2.15.0 có MPS trong build. Sandbox báo thiết bị không khả dụng, tiến trình native chạy được tensor MPS và toàn bộ `panels`. Dùng bản sao trong RAM của model local ở chế độ eval, ảnh từ `original.png` của 003, 006, 012, 019, 025, thu về kích thước phân tích 1.000×1.440. Đo wall time của cả `panels`, gồm tiền/hậu xử lý, đồng bộ MPS ở ranh giới timer. Cùng một tiến trình, CPU trước, MPS sau, mỗi thiết bị một vòng khởi động rồi hai vòng đo. Thời gian tải model trước hai nhánh là **13,842 s**.

| Thiết bị | Chuyển model | Trang đầu vòng khởi động | Trung vị 10 lượt warm | Khoảng warm |
|---|---:|---:|---:|---:|
| CPU, 2 luồng | 0,018 s | 1,367 s | **0,408 s** | 0,366–0,472 s |
| MPS, cùng dtype | 0,174 s | 2,692 s | **0,549 s** | 0,440–0,776 s |

Tọa độ nguyên và thứ tự panel trùng CPU trên cả 5 trang ở cả ba vòng. Trung vị MPS cao hơn CPU khoảng 35% trong điều kiện này. Chỉ đo layout, chưa đo throughput cả pipeline hay peak unified memory khi Photoshop chạy cùng. **Defer MPS cho MAGI.** Lần tải 13,842 s diễn ra trong tiến trình mới và gồm cả khởi tạo thư viện. Cần đo riêng chi phí nạp lại sau eviction trong cùng tiến trình. Giữ model có thể chiếm chỗ của clean. Ghi số cache miss, RSS và pressure khi đổi stage. Chỉ thử kéo dài vòng đời model nếu có miss lặp lại. Nghiệm thu theo wall time tổng giảm ít nhất 5%, không tăng swap kéo dài và giữ tọa độ, thứ tự panel cùng kết quả OCR trên tập kiểm tra.

## 6. Photoshop bridge và lưu PDF có layer — Adopt phép đo theo stage

Lilybeta MIT `3f75b9b`, `app/core/psd_export.py:302 PhotoshopExporter` giữ kết nối COM trên Windows và `:313 export` gửi mô tả trang một lần qua JSX. Nhánh `:333 export_without_photoshop` raster hóa chữ. MMT chạy JSX trong Photoshop trên Mac, bridge `scripts/core.jsxinc:165 request` chờ response qua file và poll 120 ms ở dòng 221. `Photoshop_Typeset.jsx:735 build` đã làm nhiều thao tác trong cùng JSX. Phần có thể kế thừa là gom yêu cầu độc lập theo trang và đo số lượt qua bridge, không cần port COM.

Trên 27 trang production, dàn chữ + lưu có trung vị **8,77 s/trang**. Năm PDF đã dàn được mở lại và lưu ở P00 có trung vị **1,40 s**. Không thể lấy hiệu hai số để suy ra chi phí dàn chữ vì khác mẫu và trạng thái đầu vào. Trang 014 ghi lỗi đĩa khi Photoshop thực hiện Save a Copy. Nguyên nhân sâu hơn chưa xác minh.

**Thử trên bản sao native.** Bấm giờ mở/duplicate, từng RPC và thời gian backend, dry-run layout, tạo text/effect, thêm overlay, save lần đầu, retry/copy tạm, ghi sidecar và đóng. Đo số round trip và byte ghi. Giữ `pdfSaveOptions` và retry giữ layer tại `scripts/core.jsxinc:1228,1284,1331`. Chỉ thử gom RPC sau khi thấy thời gian bridge chiếm đáng kể, giữ các ranh giới cancel/checkpoint. Phần có thể tiết kiệm bị giới hạn bởi tổng round trip thừa đo được. Thêm timestamp theo stage và log theo trang có overhead I/O nhỏ cần đo, còn gom lệnh có thể làm chậm phản hồi hủy.

**Nghiệm thu.** Timer tăng wall time dưới 2% so với cùng lượt không bật đo. Nếu thử gom lệnh, yêu cầu giảm ít nhất 10% stage bị tác động, không tăng retry hoặc p95 tổng đáng kể. Mở lại PDF trong Photoshop và so pixel composite, cây layer, nội dung text chỉnh sửa được, font, hiệu ứng, z-order và trạng thái ẩn. Lỗi ghi đĩa phải giữ bản xuất hợp lệ trước đó và trang cần retry trong checkpoint.

## Kế hoạch benchmark chung

1. **Mẫu và đối chứng.** Ghim `3ea1760` và phiên bản Photoshop/torch, model hash, profile màu, chế độ pressure. Dùng bản sao snapshot, mapping và log 000–027. Đưa trang lỗi 014 vào bộ kiểm tra phục hồi riêng. Dùng 005/006/008/021/026/027 để đối chiếu audit clean, lấy thêm các trang có cờ inpaint. Chụp cùng cấu hình cho một mẫu Vol 36+ trước khi khái quát.
2. **Replay dịch offline.** Provider giả trả đúng response đã ghi cho cùng chữ ký request và tái hiện độ trễ draft/review từng nhóm. Gặp chữ ký lạ thì dừng phép so sánh. Ghi timeline enqueue/start/end/publish để phân biệt thời gian chờ với thời gian tính toán. Xác minh thứ tự payload, revision và context theo log. Chi phí provider thật nằm ngoài replay.
3. **Ghép cặp A/B.** Mỗi lần thay một biến. Tách cold theo tiến trình và warm theo worker còn sống, đảo thứ tự A/B, ít nhất ba cặp sau warm-up. Ghi wall time toàn job, trung vị/p95 theo trang, thời gian chờ, cache hit/miss, byte tạm, peak RSS, memory pressure và swap delta. Với mẫu nhỏ, kèm số đo từng lượt và độ phân tán. Các phần trăm nghiệm thu ở trên là ngưỡng đề xuất, chưa phải tốc độ đạt được.
4. **Phục hồi.** Chèn hủy giữa OCR và publish, lỗi 402 trước khi chốt nhóm, sửa một segment lúc worker đang chạy, lỗi lưu và restart sau khi tạo PDF. So sánh bản ghi đã duyệt, source hash, manifest, ordinal, mapping và layer sau resume. Khi khác đối chứng ngoài phạm vi chỉnh sửa, giữ đường chạy tuần tự và lưu ca sai để tái lập.

## Backlog Defer / Reject

| Kỹ thuật | Quyết định R01 |
|---|---|
| Mixed precision, Core ML hoặc chuyển model MAGI sang backend mới | **Defer.** Đo native cho thấy MPS cùng dtype chậm hơn trên mẫu hiện tại. Ưu tiên đếm cold load và đo cạnh tranh bộ nhớ. |
| Fixed-size tensor buckets | **Defer.** Runtime dùng mặc định cho ROCm để tránh chi phí biên dịch lại. Test tại `test/test_per_block_inpainting.py:406` xác nhận MPS mặc định tắt. Chưa có trace M4 cho thấy recompilation là điểm nghẽn. |
| Worker pool không giới hạn, dịch song song nhóm dùng chung Memory | **Reject.** Gây tranh tài nguyên hoặc dựng context trước khi nhóm trước được chốt. |
| Scan trực tiếp mọi JPEG L, flatten PDF hoặc thay native bằng PSD chữ raster | **Reject cho đường production này.** A/B grayscale đã đổi OCR và clean. Đầu ra cần text/layer sửa được. |
| Viết lại Clean Engine hoặc thay kho project để tăng tốc | **Defer.** Chưa có phép đo cho thấy cần thay toàn subsystem. |

R01 hoàn tất ở mức nghiên cứu. Các đề xuất chỉ chuyển sang quyết định kiến trúc sau benchmark và phản biện R05.

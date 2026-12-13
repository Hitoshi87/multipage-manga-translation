# Kiến trúc MMT V6 trước khi tách app

**13/12/2026 · Bản phát triển cục bộ từ `a92d026`, gồm Smart Vision 6.1–6.3.1 và Visual QA 6.4.1 Beta.** Tài liệu mô tả mã đang có trên máy. Mốc GitHub V6.0.0, giao diện 1107, phiên bản bộ dịch V4 và QA v7.4 là các hệ phiên bản riêng.

**Quyết định đề xuất.** Tách giao diện và hàng đợi trước. Giữ Python làm nơi xử lý nghiệp vụ và quản lý project. Giữ Photoshop làm nơi tạo và mở kiểm lớp chữ trong bản app đầu. Viết thử luồng xuất từ một project đã dịch để kiểm chứng khả năng sửa chữ trước khi chuyển toàn bộ giao diện.

Bản phát triển có thêm [Koharu HighRes 1920 Beta](KOHARU_MMT.md) cho lượt quét AI mới. OCR nhận crop đã che chữ lân cận, clean dùng bằng chứng bảo vệ riêng, dàn chữ theo eo bóng cần bật tùy chọn.

## 1. Sơ đồ từ ảnh đến thành phẩm

```text
 NGƯỜI BIÊN TẬP
     │  chọn trang, profile, vùng và xác nhận
     ▼
 Photoshop + ExtendScript / ScriptUI ◄──── JSON, trạng thái, đường dẫn ────► Python worker
     │                                                                          │
     │                                    Ảnh gốc, mã băm, manifest và thứ tự đọc
     │                                             │                       │
     │                         NHÁNH CHỮ           ▼         NHÁNH ẢNH     ▼
     │                         OCR + kiểm nguồn              Vùng và mặt nạ
     │                                   │                        │
     │         MAGI ──► gợi ý vai ───────┤                 Lựa chọn clean
     │      Smart Vision* + lọc 6.3.1    │                 theo từng vùng
     │                  duyệt vai ───────┤                        │
     │                                   ▼                        ▼
     │        SQLite* ──► Memory* ──► ghép prompt           Engine + kiểm nét
     │                  Story RAG* ──────┤                  overlay + cảnh báo
     │                                   ▼                        │
     │                    Dịch V4 → QA → duyệt câu               │
     │                                   │                        │
     │                          Mapping chữ và yêu cầu clean ─────┘
     │                                   │                        │
     ▼                                   ▼                        ▼
 Photoshop dựng trên bản sao ◄──── chữ, kiểu, vùng an toàn + lớp clean đã chọn
     │
     ├──► PSD / Photoshop PDF giữ layer → mở kiểm → công bố → biên nhận
     └──► bản phẳng để xem hoặc phát hành

 Sửa tay → đề xuất dữ kiện* → editor duyệt → SQLite cho lượt sau
```

Dấu * chỉ chức năng tùy chọn. Sơ đồ biểu diễn phụ thuộc dữ liệu. Khi xuất tự động, mapping quyết định vùng cần clean trước khi engine dựng overlay. Cũng có đường chạy chỉ clean, nhập bản dịch có sẵn hoặc dàn lại từ project mà không gọi dịch. Hai nhánh dùng chung tọa độ và ảnh gốc. OCR đọc chữ. Clean thay pixel trên lớp riêng. Sửa nhầm ký tự 口/ロ không cấp thêm quyền xóa nét tranh.

## 2. Tính năng nào chạy sẵn

Bảng áp dụng cho cấu hình mới trong mã. Profile đã lưu, preset cho bộ truyện, lựa chọn ở từng tab và lượt đang tiếp tục có thể khác. Khi chẩn đoán, xem cấu hình thực của lượt và phiên bản engine.

| Thành phần | Mặc định hoặc điều kiện | Nơi chạy và cách kiểm tra |
|---|---|---|
| Scan và thứ tự đọc | Có đường OpenCV. UI chọn theo model sẵn có, có thể tự chọn MAGI cho thứ tự đọc | Tại máy. Xem manifest, thứ tự vùng và model |
| OCR | Tùy lệnh, ngôn ngữ và gói model. Có thể nhập hoặc sửa tay | Tesseract, Baberu và các bộ xử lý chữ in tại máy. Kiểm nguồn từng vùng |
| MAGI gợi ý người nói, nghe | Quét và gán mẫu riêng, Beta | Tại máy. Bật thứ tự MAGI chưa tạo ID nhân vật đã duyệt |
| Smart Vision và lọc 6.3.1 | Chọn theo trang, Beta. Bộ lọc tự chạy khi xử lý phản hồi mới hoặc cache hợp lệ | Ảnh lên API khi xác nhận gửi. Đối chiếu vai tại máy. Chỉ là gợi ý |
| Profile dịch mới | `openai_compatible`, `vision_mode=off`, `auto_accept=false` | Chỉ gửi khi thực hiện tác vụ. Xem endpoint, model và bản xem trước |
| Visual QA 6.4.1 | Tắt mặc định, gọi sau dịch trên một trang | Gửi ảnh đánh số, OCR và bản dịch nghĩa đã lưu khi xác nhận. Cảnh báo tại máy, editor duyệt riêng |
| Dịch kèm ảnh | Bật `target_crop` hoặc `page` | Gửi ảnh theo profile. Quyền riêng với Smart Vision và OCR ảnh |
| Local / Hybrid | Cần endpoint và model chạy được, chỉ văn bản | Kiểm đường đi thực tế và quyền chuyển sang cloud |
| Series Memory và ngữ cảnh cảnh | Cần cấu hình kho và liên kết. `scene_context` tắt khi chưa chọn | SQLite và ghép ngữ cảnh tại máy. Trích đoạn được chọn có thể lên API |
| Story RAG | `off`. Chọn Exact hoặc E5 với `semantic` | Truy xuất tại máy. Xem dữ kiện thực sự vào yêu cầu và trạng thái dự phòng |
| QA | Có kiểm định dạng và ID. Profile mới có `strip_honorifics=true`. `dialogue_review` tắt theo mặc định chung | QA ngữ cảnh v7.x là tùy chọn theo chuỗi điều kiện. Duyệt riêng trước xuất |
| Clean | Registry chọn Baseline khi chưa có lựa chọn. 1107, Art Draft và P5 phải chọn theo điều kiện | Tại máy. Kiểm preview, lý do giữ lại và lớp clean |
| Dàn nhiều thùy | Beta, mặc định tắt | Kiểm chữ tràn, cỡ và vị trí sau render |
| Xuất | Tab thủ công ưu tiên PSD. Luồng đơn giản ưu tiên Photoshop PDF có layer, có thể thêm PSD | Photoshop mở kiểm. PDF phẳng, JPEG và PNG không giữ Type Layer |

**Lưu ý model API.** Carbon là model dùng trong phép đo Vision. Mã khởi tạo profile và ô nhập mới còn giá trị `deepseek-ai/deepseek-v4.1-flash-1017` trên tuyến Vilao. Giá trị này không chứng minh model còn phục vụ. Đọc profile đã lưu, đối chiếu model trả về và giá trước khi chạy. App nên kiểm khả năng nhận ảnh thay vì suy từ tên model.

## 3. Các tiến trình và ranh giới trách nhiệm

| Lớp | Trách nhiệm hiện tại | Điểm vào mã nguồn |
|---|---|---|
| Photoshop | Chọn tài liệu, đọc và dựng lớp, native text, lưu, mở kiểm | [Photoshop_Typeset.jsx](../../Photoshop_Typeset.jsx), [core](../../scripts/core.jsxinc) |
| Giao diện và sửa tay | Hàng chờ, vùng, style, hỏi đáp, vai, duyệt dữ kiện và sửa lỗi | [batch editor](../../scripts/batch_editor.jsxinc), [Series Memory](../../scripts/series_memory.jsxinc), [repair](../../scripts/repair.jsxinc), [style](../../scripts/style_manager.jsxinc) |
| Giao tiếp | Định tuyến thao tác JSON, trả kết quả và đường dẫn ảnh. Có worker theo job và daemon cục bộ | [CLI](../../manga_ai/cli.py), [client](../../manga_ai/daemon_client.py), [daemon](../../manga_ai/worker_daemon.py) |
| Máy và model | Phát hiện khả năng, kiểm file, nạp model, chọn kích thước lô và theo dõi bộ nhớ | [hardware](../../manga_ai/hardware.py), [registry](../../manga_ai/model_registry.py), [UI capabilities](../../manga_ai/ui_capabilities.py) |
| Nghiệp vụ | Scan, OCR, dự án dịch, ngữ cảnh, clean, chuẩn bị dàn chữ, kiểm đầu ra | [engine](../../manga_ai/engine.py), [service](../../manga_ai/translation/service.py), [output](../../manga_ai/translation/output_integrity.py) |
| Giám sát | Điều phối Photoshop trên macOS, theo dõi trạng thái, lỗi và chạy tiếp | [supervisor](../../manga_ai/photoshop_supervisor.py), [heartbeat](../../manga_ai/worker_heartbeat.py) |

Daemon dùng loopback và token. Job có cơ chế nhận việc và theo dõi tiến độ. Giữ đường chạy qua file khi không dùng daemon. Khóa project ngăn hai tác vụ cùng ghi. JSON được ghi qua file tạm và thay thế. Một lần ghi JSON an toàn chưa đảm bảo cả cặp PSD và PDF được công bố cùng lúc. Việc đó do lớp xuất và phục hồi quản lý.

## 4. Dữ liệu và định danh

| Đối tượng | Nội dung và quy tắc | Khi thay đổi |
|---|---|---|
| Ảnh gốc và bản chụp | Pixel, kích thước, mã băm. Kiểm ảnh mở khớp ảnh đã scan | Xác minh lại trước khi ghép kết quả cũ |
| Manifest `schema=1` | Vùng, `box` và `safe` theo pixel ảnh gốc, tọa độ phân tích lưu riêng, đường dẫn mask và bằng chứng OCR | Quét lại phải đối chiếu ảnh và hình học. `B001` chỉ duy nhất trong một trang |
| Project JSON `schema_version=1` | Trang, segment, profile theo phiên bản, lượt, nhóm, kết quả, lịch sử chỉnh sửa | Giữ ID ổn định khi có căn cứ. Đổi nguồn hoặc profile thì kiểm phiên bản và chuẩn bị lượt phù hợp |
| Liên kết Memory | Bộ, ấn bản, thứ tự, vị trí tập/chương/trang và nguồn đã đăng ký | Đổi thứ tự, sửa OCR hoặc thay nguồn cần kiểm lại liên kết và vai |
| SQLite schema 2 | Dữ kiện, bằng chứng, lịch sử thay đổi và truy xuất | Phê duyệt hoặc thu hồi thay đổi trạng thái kho. Bảo toàn dấu vết lượt trước |
| Cache và hồ sơ nội bộ | `.mmt-visual/` lưu quan sát ảnh. `.bilingual/` có thể chứa dữ liệu song ngữ và phản hồi | Giữ riêng tư, kiểm khóa trước khi tái dùng |
| Bản xuất | File thành phẩm, metadata `.lettering.json`, revision, hash, thông tin mở kiểm và checkpoint | File người dùng sửa cần đối soát trước khi xuất lại |

**Khóa dùng khi nối dữ liệu.** Trong project dùng `page_id` và `segment_id` cùng `source_revision`. Khi đối chiếu manifest hoặc kết quả clean dùng trang kèm `region_id`. Mã ngắn trong yêu cầu dịch hoặc P1, P2 trong ảnh chỉ có nghĩa trong đúng yêu cầu. Không dùng tên file hay B001 làm khóa chung cho cả bộ.

[Hợp đồng dữ liệu](data_contracts.md) · [Đọc ghi](../../manga_ai/io.py) · [Khóa project](../../manga_ai/project_lock.py) · [Scan cả tập](../../manga_ai/volume_scan.py)

## 5. Nhận diện trang và OCR

1. Chọn tập và thứ tự đọc, chuẩn hóa đầu vào, giữ ảnh gốc và thông tin để đối chiếu lại. Với JPEG hoặc bản chụp thiếu bằng chứng, cần bước xác minh ảnh.
2. Tìm khung, bóng, chữ và vùng an toàn. Các đường xử lý gồm OpenCV, detector bóng, CTD, Koharu hoặc MAGI tùy model và cấu hình. Chuyển tọa độ phân tích về ảnh gốc trước khi dàn.
3. Đọc theo hướng và ngôn ngữ. Giữ bằng chứng, phương án thay thế và cờ nghi ngờ. Kiểm chữ nhỏ, tên, nét tranh giống chữ, dấu câu, thứ tự cột và cặp 口/ロ bằng crop. Không thay hàng loạt ký tự gần giống.
4. Đưa vào project, phân biệt nguồn đã xác nhận, loại khỏi luồng, chưa đọc được và nguồn cần rà. Sửa OCR làm thay đổi căn cứ của dịch, vai và Memory. Giá trị giữ chỗ không phải câu dịch hợp lệ.
5. OCR ảnh chọn lọc là thao tác riêng khi cần đọc lại. Kiểm loại dữ liệu gửi đi trước khi dùng dịch vụ bên ngoài.

[Baberu](../../manga_ai/baberu_ocr.py) · [Chữ in](../../manga_ai/printed_ocr.py) · [Tinh chỉnh](../../manga_ai/ocr_refinement.py) · [Bằng chứng](../../manga_ai/translation/evidence.py) · [Ảnh gửi kèm](../../manga_ai/translation/vision.py)

## 6. Nhân vật, lượt thoại và Smart Vision 6.3.1

**MAGI tại máy.** Tạo khung, hộp nhân vật, liên kết chữ với nhân vật và đặc trưng ảnh. Editor gán danh tính cho mẫu. Vị trí, khung đôi, hướng đuôi bóng và độ khớp mẫu hỗ trợ suy luận. Người thấy rõ trong khung có thể đang nghe. Dữ liệu quét riêng với tên chuẩn trong SQLite.

**Smart Vision theo yêu cầu.** Chọn trang có mục tiêu phù hợp và mẫu. Lập danh sách ID tạm, đánh số vùng, dùng tối đa 12 mẫu từ các trang trước trong cùng tập, tối đa hai mẫu mỗi người. Có thể kèm ảnh trang trước liền kề cùng chương và tối đa sáu câu trước. Yêu cầu còn gồm OCR của trang, kể cả dòng ngoài mục tiêu. Giới hạn 48 dòng và 12.000 ký tự JSON theo mã hiện tại. Không có mẫu hoặc mục tiêu thì bỏ qua.

1. `smart_preview` cho biết model, máy chủ, mục tiêu và cache. `smart_roles` kiểm khóa. Nếu thiếu cache phải xác nhận gửi ảnh qua profile HTTPS hỗ trợ ảnh.
2. Kiểm model trả về, mã trên ảnh, tập ID và trùng lặp. Giữ phản hồi gốc và mã băm ảnh. Khóa phụ thuộc prompt, trang, phiên bản, mẫu, vai và nội dung yêu cầu.
3. Bộ lọc 6.3.1 so điểm theo từng danh tính, kiểm bằng chứng cùng khung và liên kết chữ, đối chiếu lượt hỏi đáp. Chỉ dùng cặp của trang trước khi có căn cứ liên tục. Mốc đổi cảnh chặn kế thừa. Trong trang đang xét có thể dùng lượt kế bên, kể cả lượt sau, để phân xử.
4. Bộ lọc có thể giữ, sửa hoặc bỏ một gợi ý chưa duyệt. Giữ riêng `smart_evidence` từ model và `role_check` khi có điều chỉnh cặp. Không ghi đè vai editor đã điền. Ý nghĩ, độc thoại, chú thích, lời kể hoặc đổi người nghe cần kiểm riêng.
5. Xác nhận OCR, đăng ký nguồn và duyệt vai trên đúng revision. Liên kết bằng chứng Vision khi có. Duyệt người nói và nghe không tự phê duyệt quan hệ hoặc cách xưng hô.

[MAGI](../../manga_ai/translation/visual_roles.py) · [Smart Vision](../../manga_ai/translation/smart_vision.py) · [Đối chiếu 6.3.1](../../manga_ai/translation/role_consensus.py) · [Thao tác duyệt](../../manga_ai/translation/memory_workbench.py)

## 7. Series Memory, SQLite và Story RAG

**Cách nối tập.** Project giữ liên kết tương đối đến kho SQLite và tệp đăng ký nguồn. Chọn đúng `series`, `edition` và `order_revision`, đặt vị trí tập, chương, trang. Auto-link dùng lại kho đã liên kết khi khớp phạm vi. Hai thư mục giống tên chưa đủ để nhập chung kho. Thay bản in, thứ tự chương hoặc nguồn phải rà liên kết trước khi tái dùng.

| Nhóm bảng | Vai trò |
|---|---|
| `memory_state`, `scopes` | Phiên bản kho, phạm vi bộ và ấn bản |
| `evidence` | Vị trí câu chuyện, trang, phiên bản nguồn, thứ tự, tham chiếu và cảnh |
| `facts` | Chủ thể, đối tượng, giá trị, loại, độ tin cậy, mốc được biết và khoảng hiệu lực |
| `changes`, `retrievals` | Lịch sử quyết định và dấu vết truy xuất |
| `story_facts`, `story_sources` | Dữ kiện truyện và liên kết nguồn cho truy xuất khi dùng tính năng |
| `visual_sources` | Liên kết bằng chứng ảnh cho đề xuất phù hợp khi có |

**Vòng đời.** `proposed → approved` hoặc `proposed → rejected`. Dữ kiện đã duyệt có thể chuyển sang `revoked`. Tách tên, bí danh, danh xưng, vai, thuật ngữ, quan hệ, xưng hô, sự kiện, cảnh và tóm tắt chương. Quan hệ và xưng hô có chiều A nói với B. Không suy đảo chiều. Ví dụ 味沢 có thể nối với Ajisawa qua tên chuẩn đã duyệt. Shinjuku là địa danh, cần kiểm đúng loại và nguồn trước khi đưa vào nhóm tên.

**Trình tự chọn ngữ cảnh**

1. Xác minh phạm vi, thứ tự, nguồn và trạng thái duyệt. Kiểm thời điểm câu chuyện đã biết `known_from` và khoảng hiệu lực `valid_from` đến trước `valid_until`. Loại nguồn lỗi thời, tập kiểm thử được bảo vệ và thông tin chưa tới lượt.
2. Chọn tên, thuật ngữ và xưng hô khớp đúng người, chiều và câu. Bộ lọc cảnh giới hạn lời thoại lân cận. Sổ thuật ngữ của lượt chỉ tham chiếu nhóm trước đã hoàn tất và còn khớp nguồn.
3. Story RAG tắt vẫn có thể dùng Memory. Exact tìm bằng chứng khớp chữ. E5 bổ sung tương đồng ngữ nghĩa trên tập đủ điều kiện. Khi phần ngữ nghĩa lỗi, có thể ghi `exact_fallback`. Cần phân biệt lần E5 thực chạy với lần rơi về Exact.
4. Giới hạn độ dài, gắn `target_ids` và ghép vào payload. Xem context nhóm để phân biệt ứng viên, mục bị loại, mục đã gửi và phần trả về. Có dữ kiện trong payload chưa chứng minh model dùng đúng.
5. Đề xuất tóm tắt chương và học từ sửa tay đi qua hàng duyệt. Sửa một câu ở project không tự huấn luyện lại model. Khi sao lưu, giữ cả project, binding, kho và nguồn liên quan.

[SQLite](../../manga_ai/translation/series_memory.py) · [Liên kết](../../manga_ai/translation/series_context.py) · [RAG](../../manga_ai/translation/story_retrieval.py) · [Tóm tắt và học](../../manga_ai/translation/chapter_learning.py) · [Cảnh](../../manga_ai/translation/scene_context.py)

## 8. Dịch V4, API và QA v7.4

**Từ nguồn đến câu được duyệt.** Lập chỉ mục → kiểm OCR → đóng phiên bản profile và nguồn → chia nhóm → ghép prompt và ngữ cảnh → Draft → Review nếu bật → QA → editor duyệt → chốt câu dàn. Nhánh nhập bản dịch có sẵn cho phép bỏ lượt gọi model. Nếu câu quá dài, giữ câu dịch và câu dàn riêng để kiểm ý trước khi thu ngắn.

- **Profile** chứa hướng dẫn chung, phong cách, chính sách Việt hóa, thuật ngữ, nhân vật, quy tắc xưng hô, provider, model và giới hạn. Cấu hình chung khởi tạo nhóm 20, tối đa 24.000 ký tự đầu vào, 6 câu ngữ cảnh. Các giới hạn khác và biên trang có thể chia nhóm nhỏ hơn.
- **Giao vận** dùng adapter tương thích OpenAI, local hoặc hybrid. Kiểm quyền gửi cloud khi dùng hybrid. Mã rút gọn trong một số lượt văn bản phải được ánh xạ trở lại segment. Kiểm JSON, đủ ID, đúng thứ tự, không lặp và không để sót giá trị giữ chỗ. Ghi từng lần thử, trạng thái, usage nếu có và kết quả theo nhóm.
- **QA câu** kiểm tên, hậu tố, thuật ngữ, xưng hô và cờ nghi vấn. Điều kiện kỹ thuật đạt vẫn cần kiểm nghĩa, ai làm gì cho ai, phủ định và sắc thái. Tiếp tục lượt cũ theo snapshot. Khi đổi prompt, OCR hoặc cấu hình ngữ cảnh, kiểm revision và tạo lượt mới khi cần.
- **Duyệt** tách chấp nhận câu dịch, duyệt câu dàn và cho xuất trang. Có luồng nháp để xem trước. Tự chấp nhận câu sạch cờ là tùy chọn có rủi ro.

| Cờ tăng dần trong Series Memory | Tác dụng và điều kiện |
|---|---|
| `context_qa` | Bật kiểm tra ngữ cảnh theo dữ kiện |
| `require_context` | Cần `context_qa` và Story RAG đang bật. Kiểm yêu cầu có ngữ cảnh |
| `repair_context` | v7.2, yêu cầu bước trên, `dialogue_review=true` và dịch chỉ văn bản. Giữ bản gốc và chờ duyệt |
| `utterance_context` | v7.3, thêm khung phát ngôn, loại lời và người tham gia |
| `turn_review` | v7.4, kiểm đổi người nghe trong bóng, tên công ty và tiếng lóng. Lượt mới dùng `context_qa_version=11` |

Khi một bóng đổi người nghe, editor chỉ rõ mốc cụm chữ Nhật duy nhất trong câu và người nghe tiếp theo. Giữ nguyên ID bóng. Cần kiểm lại khi thay OCR. Không ép sửa tự động v7.2 vào câu có dấu hiệu đổi vai.

[Prompt](../../manga_ai/translation/prompts.py) · [Nhóm](../../manga_ai/translation/grouping.py) · [Provider](../../manga_ai/translation/providers.py) · [Local](../../manga_ai/translation/local_provider.py) · [QA](../../manga_ai/translation/qa.py) · [Sửa ngữ cảnh](../../manga_ai/translation/context_repair.py) · [Đổi vai](../../manga_ai/translation/turn_review.py) · [Autopilot](../../manga_ai/translation/autopilot.py)

## 9. Clean và bảo vệ nét tranh

Dữ liệu vào gồm ảnh gốc, manifest, vùng chọn, mapping và phiên bản engine. Preview dùng kết quả từ engine đã chọn. Chỉ xử lý vùng có yêu cầu. Khi tiếp tục phải dùng đúng engine và kiểm phụ thuộc. Nên giữ chữ gốc nếu chưa đủ bằng chứng phân biệt nét chữ với tóc, viền, nền hoặc chi tiết mặt.

| Engine đăng ký | Mục đích | Điều kiện rà |
|---|---|---|
| `baseline-1` | Đường mặc định, dùng logic nền và mask cơ sở | Kiểm vùng mơ hồ và thao tác ép clean |
| `1107-shadow-0.5` | Kiểm bóng, chữ, mặt nạ, đầu nhân vật và vùng dễ mất nét | Cần model tương ứng, kiểm vùng cảnh báo |
| `art-draft-0.1` | Dùng phát hiện chữ và LaMa để phục hồi nền phức tạp | Bản nháp cần nhìn lại. P5 là thử nghiệm riêng của Art Draft, không dùng trong preview |

Kết quả `result_schema=1` có `region_results` theo vùng, quyết định `applied`, `review` hoặc `skip`, mã lý do, tổng số, mask, overlay và trace. Dùng trường chuẩn để đếm. Một vùng review có thể đồng thời xuất hiện trong trường skipped tương thích cũ. Lưu lớp riêng theo vùng khi có, dùng overlay cả trang khi cần. Kiểm chữ sót, viền vỡ, nền nối sai và độ tương phản sau ghép.

[Registry](../../manga_ai/engines/__init__.py) · [1107](../../manga_ai/engine_1107.py) · [Art Draft](../../manga_ai/engine_art_draft.py) · [Lớp clean](../../manga_ai/clean_layers.py)

## 10. Dàn chữ và xuất giữ layer

**Dàn tiếng Việt.** Planner nhận vùng an toàn, câu dàn, kiểu chữ, cỡ, xuống dòng và căn chỉnh. Photoshop đo font thật và tạo Type Layer. Dàn nhiều thùy phải kiểm thứ tự đọc, tràn, dấu tiếng Việt và số lớp dự kiến. Giữ khả năng sửa chữ trên từng lớp. Ảnh preview trong app chỉ dùng xem trước cho tới khi so với bản render native.

| Bước | Hợp đồng của đường xuất cần giữ khi tách app |
|---|---|
| `translation_output_preflight` | Kiểm thư mục, tên sau chuẩn hóa, định dạng, khả năng tạo liên kết và giao dịch dang dở |
| `translation_output_inspect` | Đối chiếu nguồn, revision, mapping, render và biên nhận. Dùng `include_mapping=true` và `editable_only=true` cho luồng cần sửa chữ |
| Dựng tạm và mở lại | Photoshop lưu vào vùng tạm. PDF cần `pdfLayers=true`. Kiểm riêng từng file, kích thước, vùng, nội dung Type Layer và hiển thị |
| `translation_output_publish` | Gửi lại revision, `stage` và `native_verified`. Worker đối chiếu nội dung với metadata, công bố và ghi biên nhận theo file |
| `translation_output_checkpoint` | Lưu tiến độ từng trang. Khi chạy lại, kiểm file thực, hash và metadata trước khi bỏ qua |

**Trạng thái cần hiển thị.** `ready` cho phép dựng, `incomplete` còn thiếu dữ liệu, `verified` đã kiểm, `attention` cần đối soát. Dấu vết `.mmt-publish-*` có thể cho phép khôi phục giao dịch dang dở. Không tự đè bản đã sửa bên ngoài. Một PSD tốt không thể chứng minh PDF đi kèm sửa chữ được. Muốn nghiệm thu khả năng sửa, mở từng file trong Photoshop, đổi chữ có dấu, lưu, đóng, mở lại và kiểm cả lớp còn lại.

[Layout](../../manga_ai/layout_plan.py) · [Kiểu chữ](../../scripts/lettering_styles.jsxinc) · [Xuất và phục hồi](../../manga_ai/translation/output_integrity.py) · [Đối chứng Photoshop trên Vol 27](../plans/MMT_PRE_DESKTOP_AUDIT.md)

## 11. Điểm tích hợp cho app và vận hành cả tập

Các tên dưới đây là thao tác JSON của [worker hiện tại](../../manga_ai/cli.py). Chúng chưa phải API HTTP công khai. Khi làm app nên gọi lại worker từ lớp điều phối và duy trì một nơi ghi project.

| Công việc | Thao tác tiêu biểu | Điều kiện chuyển bước |
|---|---|---|
| Mở dự án và nguồn | `translation_load`, `translation_index`, `translation_source` | Ảnh có thể xác minh và ID không trùng trong phạm vi |
| OCR | `translation_auto_ocr_page`, `translation_visual_ocr_batch`, `translation_audit_ocr` | Nguồn hợp lệ hoặc có quyết định loại |
| Bộ nhớ và vai | `translation_memory` với `register`, `visual_prescan`, `visual_reference`, `smart_preview`, `smart_roles`, `roles` | Đúng revision và quyền gửi. Duyệt dữ kiện riêng |
| Dịch | `translation_prepare`, `translation_resume_or_prepare`, `translation_preview_group`, `translation_run_group`, `translation_review_group` | Chọn đúng snapshot. Không gọi lại nhóm đã hoàn tất khi tiếp tục |
| Hàng chờ và duyệt | `translation_autopilot`, `translation_review_queue`, `translation_accept`, `translation_approve_lettering` | Tách lỗi kỹ thuật, câu cần sửa, duyệt và câu dàn |
| Dựng | `translation_mapping`, `translation_draft_mapping`, `translation_verify_page`, `run_engine` | Không dùng nháp thay quyết định duyệt. Đối chiếu ảnh, engine và font |
| Xuất và tiếp tục | Bốn thao tác `translation_output_*` ở mục 10 | Kiểm file đã có trước khi chạy lại |

**Các đường phụ trợ.** Công cụ còn có đối chiếu bản song ngữ, rà cách xưng hô, gợi ý khớp bản tham khảo, nhập phản hồi sửa tay, rút câu và vẽ lại tiêu đề. Giữ căn cứ theo vùng và cho người biên tập quyết định. Không tự nhập các gợi ý này thành dữ kiện dùng chung.

[Rà xưng hô](../../manga_ai/translation/address_review.py) · [Song ngữ](../../manga_ai/translation/bilingual.py) · [Tham khảo](../../manga_ai/translation/reference_review.py) · [Phản hồi](../../manga_ai/feedback_importer.py) · [Rút câu](../../manga_ai/translation/shorten.py) · [Tiêu đề](../../manga_ai/title_redraw.py)

**RAM, swap và thời gian.** Chia lô theo cấu hình máy, giới hạn model cùng cư trú, theo dõi tiến độ và giải phóng tài liệu đã xử lý. Khi đo cần tách thời gian nạp model, OCR, API, clean, dàn, lưu và mở kiểm. Ghi cả swap đầu/cuối, đỉnh RAM và dung lượng scratch. Dùng cùng tập, font, trạng thái cache và cấu hình render. Báo thời gian chạy lại từ project riêng với thời gian chạy từ ảnh gốc chưa có OCR hay bản dịch.

## 12. Quyền riêng tư, chi phí và phân phối

| Đường dữ liệu | Có thể rời máy | Kiểm soát cần giữ |
|---|---|---|
| MAGI, lọc 6.3.1, SQLite, Exact và E5 tại máy | Không cần gửi truyện để chạy các bước cục bộ khi đủ model | Cache vẫn có nội dung riêng tư. Tách khỏi gói mã nguồn |
| Dịch văn bản, review, hybrid có cloud | Câu Nhật, lời trước, hướng dẫn, tên, vai, dữ kiện và bản nháp tùy yêu cầu | Xem endpoint và nội dung gửi. Chỉ chọn dữ kiện cần thiết |
| OCR ảnh, dịch kèm ảnh, Smart Vision | Crop hoặc cả trang, có thể lộ cảnh bên cạnh. Smart Vision còn có mẫu nhân vật và trang trước | Cho xem phạm vi ảnh, model, số yêu cầu và quyền gửi riêng. Không gửi tệp SQLite |
| Khóa, log và bản sao | Khóa đọc từ biến môi trường hoặc tệp khóa của người dùng. Log và cache có thể chứa dữ liệu truyện | Không đưa khóa vào project, prompt, ảnh chụp lỗi hoặc gói phân phối |

Phân biệt ước tính từ bảng giá, usage do provider trả về và chi phí đã đối soát. Cache hit không phải yêu cầu trả phí mới. App cần hạn mức riêng cho từng lô, kể cả thử lại và review. Kiểm giấy phép mã, font, trọng số, tải model, tài nguyên và khả năng dùng trên máy sạch trước khi đóng gói.

[Cài đặt](../runtime/installation.md) · [Giấy phép](../implementation/LICENSE_RESOLUTION_REPORT.md) · [Danh sách gói nguồn](../../scripts/source_bundle_files.txt) · [CI](../../.github/workflows/tests.yml)

## 13. Mức đã kiểm chứng và các việc còn mở

| Hạng mục | Bằng chứng hiện có | Giới hạn và bước kiểm kế |
|---|---|---|
| Smart Vision 6.3.1 | 180 vùng, 33 trang Vol 31–33. 28 phản hồi dùng lại, 5 trang bỏ qua vẫn tính. 0 đ mới. Sai 57 → 10, cần xử lý 98 → 69 | Bộ dùng để chỉnh quy tắc. Chưa đo độc lập. Rà nhầm MC, nhân vật mới, người ngoài khung và thời gian thực của editor |
| Vai so với MAGI → 6.3 → 6.3.1 | Người nói 54 → 101 → 107 trên 152. Người nghe 15 → 72 → 89 trên 130. Đúng cả cặp 15 → 55 → 84 trên 128 | Cặp điền đủ giảm 100 → 90 so với 6.3. Trong 69 vùng còn việc có 10 sai, 40 thiếu, 19 chưa rõ |
| Dịch và RAG | Vol 29 có 62 → 78 trên 85 bóng nhận cả Memory và RAG trong phép đo v7.4 | Hai lượt chấm mù chưa cho thấy giảm lỗi ổn định 20%. Đo nghĩa, tên và xưng hô riêng trên bản sao mới |
| PSD và PDF | Đợt kiểm trước trên Vol 27 mở được 12 PSD và 12 PDF, 66/66 lớp chữ mỗi định dạng | Đã có dịch và OCR. Chưa kết luận cho cả tập, mất điện giữa lúc ghi hoặc app mới |
| Clean, OCR và dàn | Có bằng chứng và hàng chờ theo vùng | Cần đo trang phải sửa, nét tranh bị mất, chữ sót, OCR sai và độ đọc được thay vì chỉ đếm file xuất thành công |

**Visual QA 6.4.1 Beta.** Trong Duyệt bản dịch, gọi `translation_visual_qa_preview` để xác định trang, endpoint, số câu và khóa cache. Sau xác nhận, `translation_visual_qa` đối chiếu revision, ảnh, bản nháp và ngữ cảnh nhóm, gửi một ảnh trang đánh số cùng OCR và câu Việt đã lưu nếu thiếu cache. Kết quả có vùng, loại lỗi, lý do và đề xuất. Bộ lọc tại máy cảnh báo đổi tên, thay số người và một số cách gọi người nghe chưa có xác nhận. Editor quyết định lưu câu. Có thể rà tập trung vào vùng có cờ và dùng vai Smart Vision đã được editor xác nhận. Dùng lại Series Memory và Story RAG theo phạm vi, kèm OCR độc lập khi có bất đồng.

Trên 67 vùng Vol 26, hai lượt chấm mù Carbon cho 2 → 2 và 2 → 1 vùng lỗi dịch khi tách OCR. Chưa chứng minh giảm lỗi ổn định. [Mã nguồn](../../manga_ai/translation/visual_qa.py) · [Kiểm thử](../../tests/test_visual_qa.py) · [Cách bật](../runtime/upgrade-status.md)

## 14. Kiến trúc app đề xuất và thứ tự chuyển đổi

```text
 App desktop đề xuất
 ┌──────────────────────────────────────────────────────────────────┐
 │ Tauri 2 + TypeScript    Trang, hàng đợi, so ảnh, duyệt, chi phí   │
 └──────────────────────────────┬───────────────────────────────────┘
                                ▼
      Rust điều phối job, giới hạn tài nguyên, hủy và chạy tiếp
                 │                                      │
                 ▼                                      ▼
      Worker Python hiện có                   Cầu nối Photoshop / JSX
      Project + SQLite + AI                   Dựng, lưu và mở kiểm native
                 │                                      │
                 └──────────────► File theo trang ◄─────┘
                              + biên nhận do worker kiểm
```

| Mốc đề xuất | Việc thực hiện | Điều kiện nghiệm thu |
|---|---|---|
| A. Khóa hợp đồng | Chốt schema, ID, quyền đọc ghi, bản sao kiểm thử, phiên bản model và font | Project cũ mở được, di chuyển được cùng binding. Lỗi thiếu nguồn được báo rõ |
| B. App chỉ xuất | Tách JSX dựng một trang ra khỏi ScriptUI. Rust gọi worker và Photoshop. Dùng bản dịch đã lưu | Lặp lại Vol 27, đủ 12 cặp và 66 lớp mỗi định dạng. Đổi chữ, lưu, mở lại. Từ chối PDF phẳng dù PSD đúng |
| C. Hàng đợi và phục hồi | Hủy, chạy lại, kiểm file sửa tay, báo thiếu tài nguyên và tình trạng worker | Thử ngắt giữa ghi, giữa hai file, sau công bố, thiếu dung lượng. Không mất bản sửa và không tạo trùng |
| D. Màn hình biên tập | Đưa xem ảnh, OCR, vai, context, duyệt câu, clean và style vào app. Dùng lại nghiệp vụ Python | Cùng project cho cùng ID, quyết định, dữ kiện được gửi và kết quả dàn có thể đối chiếu |
| E. Phân phối | Kiểm môi trường, tải và xác minh model, quản lý khóa, cập nhật, thử máy sạch | Thử macOS trước, kiểm Windows riêng. Đo lặp tốc độ, RAM, swap, phí và lỗi trên tập mới |
| F. Tùy chọn bỏ Photoshop | Nghiên cứu writer PSD và Photoshop PDF có lớp chữ thực | Chỉ thay cầu nối khi Photoshop mở, sửa, lưu và mở lại được trên bộ độc lập với font và bố cục thật |

**Ranh giới quan trọng.** App có thể có giao diện và hàng đợi riêng trong khi Photoshop còn cần thiết cho đầu ra native. Rust điều phối tiến trình và tài nguyên. Python tiếp tục sở hữu logic dịch, bộ nhớ, quyết định clean và kiểm phiên bản. Chưa có căn cứ kết luận chuyển ngôn ngữ sẽ tự cải thiện nghĩa dịch hoặc giảm thời gian render.

[Chi tiết kế hoạch app](../plans/MMT_DESKTOP_EXPORT_PLAN.md) · [Nghiên cứu và chỉ số](../research/README.md) · [Cách bật tính năng](../runtime/upgrade-status.md) · [Tiến độ](../../MMT_PROGRESS.md)

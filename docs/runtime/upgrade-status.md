# Hướng dẫn nâng cấp và trạng thái kiểm thử MMT

Mốc code được đối chiếu là `8a33183`. Tài liệu này bao quát từ Engine 1107 đến các gói WP, SP, P và RH, gồm cả thử nghiệm Series Memory offline sau mốc đó. Các kết quả native ghi theo mẫu đã chạy trên Photoshop 26.11.7 và macOS Apple Silicon. [Lịch sử thay đổi](../../CHANGELOG.md)

## Chạy và kiểm tra sau khi cập nhật

1. Làm theo [hướng dẫn cài đặt](installation.md), tạo môi trường Python riêng và chạy `doctor` trước khi dùng Photoshop. Model được quản lý riêng theo manifest và checksum. Xem [thông báo về model](../../models/NOTICE.md) trước khi tải hoặc sử dụng.
2. Mở `Photoshop_Typeset.jsx` trong Photoshop. Dùng **Mở TXT/DOCX/XLSX** cho một file hoặc **Thư mục bản dịch** cho một nhóm file. Thử trước với vài trang trên bản sao có source, project và đầu ra riêng.
3. Khi resume, giữ cùng thư mục nguồn và đầu ra. Nếu MMT báo cần đối soát, hãy giữ PDF, sidecar và checkpoint cũ. Đối chiếu mapping, nguồn và chỉnh sửa tay trước khi thử phát hành lại trang.
4. Trước khi gửi log hỗ trợ, kiểm tra thông tin nhạy cảm trong `worker.log`, request/response JSON, project, checkout chấm mù, P1 trace và HTML. Các nhánh chẩn đoán đã kiểm có lọc credential. Artifact lịch sử và dữ liệu người dùng vẫn cần rà soát.

Từ checkout phát triển trên macOS hoặc Linux, sau khi cài dependency và Node.js:

```sh
.venv/bin/python -m unittest discover -s tests -q
for test in tests/test_*.js tests/chapter_dialog.js; do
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

# Koharu trong MMT trước khi tách app

**13/12/2026 · Beta, bật theo từng lượt quét.** Giữ đường quét cũ cho cả tập. HighRes phù hợp nhất khi người biên tập cần tìm chữ ngoài bóng và xem hình học của trang. Chi phí CPU và các lỗi đọc chữ nhỏ hiện còn lớn.

## Cách bật

1. Máy này đã cài riêng model. Trên máy mới, cài MMT và các model AI, Baberu trước. Từ thư mục dự án, dùng Python 3.12 của MMT chạy `.venv/bin/python scripts/setup_koharu_highres.py` một lần. Trên Windows dùng `.venv\Scripts\python.exe`. Thêm `--check` để kiểm tra ngoại tuyến.
2. Mở lại giao diện Photoshop, tạo project thử mới, bật detector AI và chọn **Kỹ + HighRes 1920 (Beta)**. Lựa chọn **Kỹ** mặc định giữ nguyên. Một project đã quét có thể dùng lại checkpoint cũ để bảo toàn sửa tay. Xem `detection_detail` và `koharu_highres.revision` trong manifest để xác nhận lần chạy.
3. Bật **Sắp thứ tự theo panel Koharu** để dùng khung 1920. Chọn MAGI nếu muốn MAGI xếp thứ tự và HighRes chỉ bổ sung bằng chứng. Bật **Dàn theo thùy xếp dọc (thử nghiệm)** riêng khi thử vùng dàn chữ tách đôi. Chế độ thử mask Koharu cũ vẫn dùng 1152.
4. Duyệt các dòng OCR mới. Trong project dịch, Baberu lưu ứng viên tại `ocr_review.candidate`. Sửa hoặc loại vùng trước khi dịch. Khung phát hiện thêm có mask xóa rỗng. Duyệt bản dịch không tự cấp quyền xóa nét tranh.

## Đã tích hợp vào luồng chạy

| Phần | MMT hiện xử lý | Giới hạn |
|---|---|---|
| RF-DETR Seg 2XL | [Worker riêng](../../manga_ai/koharu_worker.py) nhận ảnh RGB đã giữ tỉ lệ và đệm trắng phía phải và dưới, cạnh 1920. Xếp 160 cặp truy vấn và lớp, ngưỡng chữ 0,25, SFX 0,30, bóng 0,50, panel 0,40. Riêng hộp chữ ngang ở lề trên được chuyển thêm từ 0,18 để xét tiêu đề | CPU, giữ model tối đa 60 giây khi rảnh, giải phóng khi chuyển qua clean trong daemon. Kiểm SHA-256 và nạp trọng số nghiêm ngặt. Có hủy và giới hạn 240 giây. Không tải model trong lúc scan |
| Phát hiện và lọc trùng | [Bộ xử lý](../../manga_ai/koharu_highres.py) lưu điểm, hộp và đường bao theo pixel gốc. Lọc trùng cùng lớp, đối chiếu vùng MMT, giữ riêng SFX. Đề xuất chữ mới từ 0,35 với ngoại lệ tiêu đề lề trên bên dưới. Lọc hộp quá lớn, chữ đè SFX và hộp thiếu bằng chứng | Điểm phát hiện không đo độ đúng của OCR. Không loại vùng MMT chỉ vì HighRes phân loại khác |
| Khung và thứ tự đọc | [Engine](../../manga_ai/engine.py) dùng đường cắt theo khoảng trống giữa hộp panel, xếp theo chiều đọc, đưa bóng về từng khung. Thiếu panel thì dùng OpenCV, có thoại tự clean nằm ngoài khung thì dùng thứ tự không gian | Chưa dùng đa giác để phân giải mọi khung chồng, nghiêng hoặc lồng nhau |
| OCR | [Baberu](../../manga_ai/translation/service.py) nhận bản sao crop. Che phần mặt nạ của chữ hàng xóm và SFX bằng màu trung vị, giữ hộp chữ đích, bỏ qua nếu thiếu chủ sở hữu hoặc phải che quá 35% | Ảnh gốc, ảnh cho người duyệt và Tesseract lấy bằng chứng clean vẫn giữ nguyên |
| Kiểu chữ nguồn | Ước lượng màu mực, màu nền, kích thước thành phần liên thông và góc nghiêng tại `text[].style_hint` | Dùng để chọn cách đọc OCR. Kích thước thành phần khác cỡ font, chưa suy ra tên font hoặc tự xoay chữ Việt |
| Balloon Room Splitting | Đo eo theo hai trục trên mask bóng có hai cụm thuộc hai ID riêng. Kiểm hình học rồi tạo `room_shape` bằng hàng ngang nội thất. [Photoshop](../../Photoshop_Typeset.jsx) dùng khi bật nhiều thùy và không có giới hạn người dùng | Chưa tách một ID thành nhiều câu. Bỏ qua bóng không có eo rõ. Chưa chuyển toàn bộ thuật toán đường chéo và watershed của Koharu |
| Clean | Baseline từ chối mask đụng vùng được bảo vệ. [1107](../../manga_ai/engine_1107.py) hoàn lại pixel được bảo vệ. [Art Draft](../../manga_ai/engine_art_draft.py) giới hạn LaMa theo panel cho nét nằm gọn bên trong và loại phần bị bảo vệ khỏi overlay | Giữ viền bóng. Nét cắt ngang panel dùng đường xử lý cục bộ cũ. Không thể bảo vệ SFX bị cả hai detector bỏ sót |
| Điều phối và dịch | Quét trang lẻ và cả tập dùng chung tham số. Mỗi trang HighRes chạy một lượt, tái sử dụng kết quả cho panel, OCR, clean và dàn chữ. ID được gán sau khi xếp thứ tự. Vùng mới chờ duyệt trước khi vào dịch tự động | Sau khi đổi detector, đối chiếu theo ảnh và hộp, ID có thể thay đổi. Không tự nhập suy đoán vào Series Memory |

## Ranh giới khi làm app

| Thành phần Koharu | Quyết định cho MMT | Bước nghiệm thu |
|---|---|---|
| [Scene và lưu trữ](https://github.com/koharu-rs/koharu/tree/2f184b43b74c98a6b4302971625a85bff91aecf9/crates/koharu-scene) | Thử bộ chuyển manifest sang trang, panel, bóng, khối chữ, mặt nạ, layer. Lưu ảnh theo ô khi cần. Giữ riêng khóa vùng, ID ổn định và nguồn bằng chứng | Mở lại sau khi sửa, di chuyển, hoàn tác và ngắt khi lưu. So khớp pixel và nội dung |
| [Renderer, font và bố cục](https://github.com/koharu-rs/koharu/tree/2f184b43b74c98a6b4302971625a85bff91aecf9/crates/koharu-renderer) | Thử dàn chữ độc lập trước, sau đó canvas GPU. Giữ ngắt dòng tiếng Việt và kiểm tra tràn của MMT | So dấu tiếng Việt, chữ cong, câu dài, bóng xiên, số layer và bố cục sau mở lại |
| [PSD writer](https://github.com/koharu-rs/koharu/tree/2f184b43b74c98a6b4302971625a85bff91aecf9/crates/koharu-psd) | Ưu tiên thử ở app Rust. Writer mô tả thư mục, mask và type layer, có trường hợp chữ phối cảnh phải raster hóa | Mở và sửa chữ thật trong Photoshop. Đo thiếu font, xuống dòng và số layer. PDF Photoshop giữ bằng chứng mở lại riêng, chưa thay pipeline xuất hiện tại |
| [Pipeline](https://github.com/koharu-rs/koharu/tree/2f184b43b74c98a6b4302971625a85bff91aecf9/crates/koharu-pipeline), runtime, desktop | Tách tác vụ theo trang và vùng, khóa vùng đã sửa, giới hạn model đồng thời theo RAM. HighRes giữ model giữa các trang, cần đo thêm RAM và swap cả tập | Đo tốc độ cả tập, RAM đỉnh, hủy, phục hồi, tránh ghi đè sửa tay và chi phí API lặp |
| Dịch có ngữ cảnh | Giữ Series Memory, Story RAG Exact/E5, Translation V4, QA v7.4, Visual QA, vai nói/nghe, xưng hô có hướng, từ điển Việt, Context Inspector, duyệt dữ kiện và phản hồi người dùng | Không đổi prompt hay gọi API trong thử nghiệm detector. Muốn kết luận chất lượng dịch phải chấm riêng |

## Nguồn và phạm vi sử dụng

Đối chiếu [Koharu 0.121.4 tại commit 2f184b4](https://github.com/koharu-rs/koharu/blob/2f184b43b74c98a6b4302971625a85bff91aecf9/Cargo.toml) công bố MIT hoặc Apache-2.0. MMT viết phần kết nối Python riêng, tham khảo [xử lý ảnh, thứ tự, lọc và chia bóng](https://github.com/koharu-rs/koharu/tree/2f184b43b74c98a6b4302971625a85bff91aecf9/crates/koharu-ml/src/koharu_layout_highres), [che chữ lân cận](https://github.com/koharu-rs/koharu/blob/2f184b43b74c98a6b4302971625a85bff91aecf9/crates/koharu-pipeline/src/stages/recognize/mod.rs) và [chia cửa sổ inpaint](https://github.com/koharu-rs/koharu/blob/2f184b43b74c98a6b4302971625a85bff91aecf9/crates/koharu-pipeline/src/stages/inpaint/windows.rs).

[Thẻ model HighRes](https://huggingface.co/mayocream/koharu-layout-highres/blob/68077eb09401a46e548190ff2786bd405113ea8b/README.md) ghi Apache-2.0, có thông báo riêng cho RF-DETR. Điều khoản ảnh Manga109 và model 1152 cần xét riêng. Xem [NOTICE](../../models/NOTICE.md). Gói mã nguồn không chứa truyện, trọng số hay runtime tùy chọn.

## Mốc ban đầu trên bản sao The Chef Vol 26

Năm trang gốc 3024 × 4320. So quét AI đa tỉ lệ + OpenCV với cùng bộ quét bổ sung HighRes và thứ tự panel HighRes. Đọc Baberu tiếng Nhật dọc, so theo hộp gốc thay vì số B. Đối chiếu thêm MAGI và 1152 chỉ ở bước phát hiện panel. Trang 101 đã dùng để hiệu chỉnh ngưỡng đề xuất nên đây là kiểm tra tích hợp, chưa phải tập nghiệm thu độc lập.

| Trang | Vùng trước → sau | Baseline clean được trước → sau | Panel OpenCV / MAGI / 1152 / HighRes | Riêng HighRes, giây |
|---|---:|---:|---:|---:|
| 101 | 3 → 6 | 2 → 2 | 6 / 7 / 7 / 7 | 64,5 |
| 102 | 5 → 5 | 5 → 5 | 6 / 6 / 6 / 6 | 67,3 |
| 104 | 9 → 9 | 8 → 8 | 6 / 6 / 6 / 6 | 41,7 |
| 105 | 11 → 11 | 11 → 11 | 7 / 7 / 7 / 7 | 46,0 |
| 106 | 11 → 11 | 9 → 9 | 7 / 7 / 7 / 7 | 41,1 |
| **5 trang** | **39 → 42** | **35 → 35** | **32 / 33 / 33 / 33** | **trung bình 52,1** |
| 101 JPEG 480 × 720, chất lượng 48, tính riêng | 1 → 6 | 0 → 0 | 6 / 6 / 7 / 7 | 40,2 |

- Cả 39 hộp cũ có cùng kết quả Baberu và trạng thái. Ảnh clean baseline trùng từng pixel. Vùng còn chờ clean tăng từ 4 lên 7, nằm trên cùng 3 trang 101, 104, 106. Không có căn cứ kết luận giảm công sửa tay. Số panel bằng nhau chưa chứng minh cùng đường bao hay thứ tự đúng.
- Trang 101 có thêm ba vùng chữ thật ngoài bóng. B001 đọc đúng biển 応接室. B002 nhầm chữ trên áp phích nghiêng, B004 sai nhiều chữ nhỏ theo cột. Cần sửa hai bản đọc sau và duyệt cả ba. Ở bản JPEG, B001 và B005 đọc được biển và dấu ngập ngừng. B002–B004 cần xem lại, đặc biệt B003 biến tiêu đề thành một ngày tháng. Cả năm đề xuất bị chặn trước khi dịch.
- Ở trang 101, ép clean tất cả ID trong preview vẫn giữ nguyên 338.989 pixel được đánh dấu bảo vệ ở cả baseline, 1107 và Art Draft. Phép thử đo giao của alpha overlay với mặt nạ bảo vệ. Chưa có đánh giá toàn bộ nét tranh của cả tập. 1107 vẫn yêu cầu kiểm tra kết quả.
- Không có bóng nào đủ điều kiện dùng phòng tách đôi trong 5 trang. Đã kiểm hình tổng hợp theo hai trục và trường hợp không có eo. Chưa có ca thật kích hoạt che chữ lân cận trong mẫu này. Chưa mở PSD/PDF trong Photoshop để xác nhận dàn chữ.
- Trang 102 chạy liền từ ảnh gốc đến HighRes, OCR và preview ba engine. Bốn trang khác và JPEG dùng dự đoán HighRes thật lưu cục bộ để chạy lại bước ghép và OCR. Đo CPU ở các thời điểm tải máy khác nhau, gồm khởi động tiến trình. Không gọi dịch hay Vision trả phí.

**Trước khi đổi mặc định**, đo độc lập trên trang có nhãn vùng và thứ tự, tách nhóm chữ nhỏ, chữ ngoài bóng, SFX, scan nén và bóng nhiều thùy. Ghi tỷ lệ phát hiện đúng, bỏ sót, lỗi ký tự OCR, pixel nét tranh mất, số trang sửa tay, thời gian và RAM. So với cấu hình MAGI hiện tại, mở lại từng PSD/PDF trong Photoshop và đếm layer chữ sửa được.

## Tối ưu HighRes và OCR tiếng Nhật trên bản sao The Chef Vol 24

**Cách chạy.** Cùng CPU, AI đa tỉ lệ, panel HighRes 1920, Baberu tiếng Nhật dọc. Mỗi phiên bản chạy liên tiếp trong một tiến trình từ trang đầu, thư mục kết quả mới. Thời gian gồm lần nạp model đầu tiên. Tính riêng HighRes trong thời gian quét, sau đó cộng thời gian lập chỉ mục và OCR tự động. Không tính dịch, clean, Photoshop hoặc xuất tệp. Các số đo là một lượt mỗi cấu hình, phụ thuộc tải máy.

- Worker dùng tối đa bốn luồng CPU riêng cho Torch, tránh nhận giới hạn một luồng của Tesseract. MMT truyền ảnh 1920 bằng NumPy và đọc trực tiếp kết quả không nén. Worker chỉ dùng lại trọng số, chạy suy luận mới mỗi trang. Lợi ích nạp một lần phụ thuộc vào việc chạy liên tiếp cùng tiến trình.
- [Bộ đọc bổ sung](../../manga_ai/ocr_highres.py) chỉ thử khi xác định được một vùng chữ Nhật phù hợp và bản đọc đầu thiếu chắc chắn. Nó thử cắt theo mask, chỉnh nghiêng, tăng tương phản, tách dòng hoặc chia biển dài tại khoảng trống. So chi phí token cùng độ dài và độ giống bản ban đầu trước khi thay. Nếu có thử lại, xem `highres_ocr` trong project. Duyệt và quyền clean vẫn độc lập.
- Chép đối chứng từ ảnh trước khi xem kết quả. Đếm số phép thêm, xóa, thay bằng khoảng cách Levenshtein sau NFKC, chỉ giữ chữ và số, kể cả kana, kanji và Latin. CER là số phép sửa chia số ký tự đối chứng. Mỗi vùng có ít nhất một lỗi tính một lần. Vùng chặn dịch có thể cần loại thay vì sửa chữ. Bỏ sót phát hiện nằm ngoài CER.
- Để đối chiếu riêng các crop, dùng `.venv/bin/python scripts/benchmark_ocr.py refs.json --highres --out results.json`. Xem mẫu đầu vào trong [script](../../scripts/benchmark_ocr.py). Trường `letters_and_digits` bỏ dấu câu. Chỉ số mặc định vẫn tính dấu câu. Lệnh này so hai cách đọc trên cùng vùng, chưa áp dụng các quy tắc duyệt của project.

### Sáu trang đo tốc độ ban đầu

Trang 022, 055, 060, 061, 062, 056 có cùng SHA-256 đầu vào giữa hai lượt và giữ nguyên 26 hộp. Thử lần đầu sau khi chỉnh trên Vol 26, trước khi thêm cách chia đôi biển chữ dài.

| Phép đo | Cũ | Mới |
|---|---:|---:|
| Riêng HighRes | 254,73 s | 119,40 s |
| Quét gồm HighRes | 314,51 s | 151,13 s |
| Lập chỉ mục và OCR | 11,92 s | 12,90 s |
| Tổng quét và OCR | 326,42 s | 164,02 s |
| Lỗi trong 261 ký tự, 19 vùng | 32 | 32 |
| Vùng sai chữ | 4 | 4 |

Sau đó dùng nhóm này để chỉnh tiếp. Khi chạy lại OCR trên các vùng đã lưu, bản cuối sửa đủ ba ký tự sai tại biển nền tối 061/B003. Còn 29 lỗi ở 060/B003–B005, gồm 24 lỗi ở tiêu đề báo nhiều cột, 4 ở chữ cách điệu và 1 ở chữ Latin. Ba vùng bị chặn duyệt ở cả hai lượt. Riêng 055 có biển hiệu nhưng không phát hiện được vùng nào. Lần đo riêng khi chạy lại bước lập chỉ mục và OCR tăng từ 9,46 lên 11,16 giây. Nhóm này đã dùng để chỉnh nên không gộp vào kết quả độc lập.

### Bốn trang độc lập sau khi khóa mã

Cả hai phiên bản đọc lại từ bản sao JPEG theo thứ tự 116, 076, 072, 121. Đối chiếu SHA-256 từng ảnh và 23 hộp theo thứ tự. Cả 23 hộp giống nhau giữa hai bản. Kết quả đọc và trạng thái chờ duyệt từng vùng cũng khớp với lượt chạy lại có cố định hộp. Chấm 17 vùng có 224 ký tự, bỏ hai vùng chỉ có dấu câu và bốn vùng không có chữ rõ.

| Trang | Riêng HighRes, giây | Quét và OCR, giây | Lỗi chữ | Vùng sai chữ | Chờ duyệt |
|---|---:|---:|---:|---:|---:|
| 116 | 42,79 → 26,29 | 61,54 → 42,11 | 2 → 2 | 1 → 1 | 4 → 4 |
| 076 | 41,60 → 19,41 | 51,41 → 24,15 | 2 → 1 | 1 → 1 | 1 → 1 |
| 072 | 41,54 → 19,90 | 51,49 → 25,47 | 1 → 1 | 1 → 1 | 2 → 2 |
| 121 | 43,14 → 20,67 | 54,88 → 29,17 | 0 → 0 | 0 → 0 | 0 → 0 |
| **Tổng** | **169,08 → 86,27** | **219,32 → 120,90** | **5 → 4** | **3 → 3** | **7 → 7** |

Thời gian HighRes giảm 49,0%, quét gồm HighRes giảm từ 205,19 còn 102,58 giây. Riêng lập chỉ mục và OCR tăng từ 14,13 lên 18,32 giây do thử nhiều cách đọc. Tổng tiết kiệm 98,41 giây, tương đương 44,9%. CER giảm từ 2,23% xuống 1,79%. Chênh lệch chỉ một ký tự, chưa đủ để dự báo mức giảm lỗi cả tập.

- 076/B001 cải thiện chữ thứ hai của tên trường, còn sai chữ đầu. Hai biển nghiêng 072/B007 và 116/B001 vẫn sai cả hai. Một biển khác tự dạng kanji cũ và mới, biển còn lại thiếu hai chữ nhỏ đi cùng chữ lớn.
- Cả ba vùng sai đã nằm trong bảy vùng chờ duyệt. Bốn vùng cần xét loại là 072/B003 và 116/B004–B006. Chưa giảm số trang cần can thiệp. Không tự duyệt những vùng này.

### Thử riêng chữ nhỏ và chữ nghiêng

Lấy 15 vùng trong bốn trang độc lập, có ít nhất 5 ký tự và một mặt nạ chữ xác định, tổng 209 ký tự. Thu nhỏ mỗi chiều còn 32%, thử thêm một bản xoay 13°. Biến đổi mặt nạ theo ảnh rồi đo lại góc. Chỉ đo bộ đọc, chưa kiểm khả năng phát hiện trên ảnh giảm chất lượng.

| Điều kiện | Lỗi chữ trước → sau | Vùng sai trước → sau |
|---|---:|---:|
| Thu nhỏ | 4 → 4 | 3 → 3 |
| Thu nhỏ và xoay | 10 → 8 | 5 → 5 |

Đối chiếu riêng trên crop gốc tính cả dấu câu cho 19 vùng có tham chiếu cho kết quả 32 → 31 lỗi trên 257 ký tự và 7 → 7 vùng khác bản chép. Con số này bao gồm khác biệt về số dấu chấm. Danh sách chờ duyệt dịch dùng quy tắc riêng.

Giữ HighRes ở Beta. Ưu tiên tách các cỡ chữ trong cùng biển, kiểm chứng tên riêng trên ảnh, phát hiện biển bị bỏ sót và thử trên nhiều tập mới trước khi thay cấu hình mặc định.

Ở bản thu nhỏ và xoay, 076/B001 giảm 2 lỗi, 072/B007 giảm 1 lỗi, riêng 116/B001 tăng từ 1 lên 2 lỗi sau khi chọn bản tăng tương phản. Cần kiểm tra thêm trường hợp này trước khi cho phép tự duyệt.

## Đọc biển hiệu và báo nhiều cột · 13/12/2026

Bản thử này so với HighRes đã có worker giữ trọng số và OCR đọc lại ở phần trên. Tất cả dùng AI đa tỉ lệ, HighRes 1920, tiếng Nhật dọc, Baberu và Tesseract cục bộ trên bản sao JPEG. Mã detector và trọng số giữ nguyên. Không gửi ảnh, không gọi dịch và không dùng nội dung đáp án trong lúc OCR.

| Tình huống | Thay đổi ở bước đọc |
|---|---|
| Chữ nhỏ nằm phía trên chữ lớn | Phân cụm nét theo chiều cao, giữ nguyên từng thành phần liên thông. Kiểm lại hàng nhỏ và đối chiếu hàng lớn với kết quả đọc toàn vùng trước khi ghép |
| Tiêu đề báo, nhãn rất dài | Đo khoảng trống theo mật độ mực, đọc từ phải sang trái khi chữ dọc. Thử tách cột trên nền tối, đọc nhóm cột để giữ ngữ cảnh và đối chiếu các chỗ khác biệt |
| Phối cảnh | Thử đưa tứ giác về hình chữ nhật khi đường bao đủ rõ. Dùng đường kẻ trang báo làm bằng chứng góc nếu có nhiều đoạn đồng hướng |
| Tên và chữ dễ lẫn | Chỉ chọn cách viết từ glossary của profile hiện tại khi có ứng viên OCR trùng và không có xung đột. Dùng thêm các lượt Tesseract cho một số chữ khả nghi. Không ghi vào Series Memory. Các project đối chứng không có glossary, nên chưa đo được đóng góp riêng của glossary |
| Bóng thoại và chú thích | Đối chiếu khung chữ bên trong với khung bóng. Cần bằng chứng riêng để bỏ chữ dư hoặc khôi phục kanji. Chỉ đổi gạch dài cuối chú thích khi hình học và ký tự xung quanh phù hợp |

Mã chạy tại [ocr_highres.py](../../manga_ai/ocr_highres.py) và [ocr_print.py](../../manga_ai/ocr_print.py). Cả gợi ý sửa tay và OCR tự động đều dùng bộ đọc này. Các phương pháp bổ sung có thể làm OCR mất thêm thời gian. Xem trường `highres_ocr.method` để biết cách chọn ứng viên trước bước kiểm chứng của project. Vẫn phải duyệt vùng do HighRes đề xuất. Chuẩn duyệt và quyền clean không thay đổi.

### Các tập đã dùng để chỉnh

Đối chiếu ảnh trước khi đọc đầu ra. Chấm theo NFKC, chỉ lấy chữ và số, bỏ dấu câu và furigana phụ, tính cả ứng viên chờ duyệt. Không cộng số vùng sai chữ với số vùng bị chặn. Trang không có vùng trả về vẫn tính thời gian. Điểm ký tự không đo những vùng mà detector bỏ sót.

| Tập | Lượt đầu, vùng sai | Sau chỉnh, vùng sai | Lỗi chữ trước → sau chỉnh | Chờ duyệt |
|---|---:|---:|---:|---:|
| Vol 25 · 028, 038, 052, 076, 083, 141, 155, 167 | 8 → 8 | 8 → 3 | 37 → 6 / 377 | 2 → 2 |
| Vol 23 · 052, 058, 064, 065, 074, 076, 081, 084 | 11 → 11 | 11 → 7 | 123 → 89 / 543 | 3 → 3 |

- Mỗi nhóm ban đầu là một lần thử trên trang mới. Cả hai lượt đầu không giảm số vùng. Sau đó dùng lỗi vừa quan sát để chỉnh tiếp và chạy lại OCR trên hộp cũ. Không dùng kết quả chạy lại hai nhóm này để kết luận đạt mốc 30%.
- Vol 25 giữ đáp án chép ban đầu ở 038/B005 để báo cáo bảo thủ. Khi soi lớn thấy gốc in 痛根, khác cách viết thường gặp 痛恨. Nếu đối chiếu theo nét in thì còn 5 lỗi ở 2 vùng. Trang 076 không trả vùng dù có biển hiệu. Vol 23 trang 065 bỏ sót bảng tên.
- Thời gian đo riêng HighRes ở lượt đầu Vol 25 tăng từ 175,08 lên 185,74 giây khi có chạy thử đồng thời. Ở Vol 23 đo tuần tự, riêng HighRes 171,86 → 170,43 giây, lập chỉ mục và OCR 23,54 → 26,56 giây, quét và OCR 232,66 → 236,75 giây. Đây là số đo trước lượt chỉnh cuối. Cùng mã HighRes, mỗi bản chạy một lần từ thư mục trống. Chưa đo tốc độ xuất cả tập.


## Kiểm tra tiêu đề lề trên · 13/12/2026

Tách ba bước kiểm tra gồm điểm mô hình trước khi lọc, hộp còn lại sau worker và quyết định thêm vùng ở `extra_regions()`. Manifest cũ chỉ chứa các hộp đã qua worker và giải mã. Khi cần phục hồi hộp dưới ngưỡng worker, hãy quét lại trên bản sao trong thư mục mới, giữ nguyên project đã biên tập.

| Bản sao | Điểm chữ / SFX cùng hộp | Nguyên nhân trước sửa | Quyết định |
|---|---:|---|---|
| Vol 21 · 017 | 0,1916 / 0,0596 | Worker loại trước khi giải mã. Hộp cũng rộng hơn 6 lần chiều cao | Đề xuất B006 để duyệt |
| Vol 21 · 143 | 0,4613 / 0,0428 | Worker đã trả hộp 654 × 81 px. Bộ lọc lề trên loại hộp theo tỷ lệ | Đề xuất B008 để duyệt |
| Vol 23 · 148 | 0,2241 / 0,3075 | Biển phía dưới qua ngưỡng SFX, dưới ngưỡng chữ | Giữ bảo vệ SFX |
| Vol 25 · 076 | 0,0630 / 0,1611 | Hộp biển dọc bên phải dưới cả hai ngưỡng | Cần khoanh vùng thủ công nếu dịch biển |

Ngoại lệ chỉ áp dụng cho hộp trong 8% lề trên, cao 1,2–5% chiều cao trang, rộng ít nhất 10% chiều rộng trang và tỷ lệ rộng/cao 3–20. Cần ít nhất ba đường bao cao từ 40% chiều cao hộp, trải trên ít nhất 60% chiều rộng. Vẫn kiểm tra trùng và SFX. Đây là tiêu chí thử nghiệm trên The Chef. Có thể nhầm đầu trang lặp lại có cỡ chữ lớn với tiêu đề chương.

Hai tiêu đề được tìm lại có phần chữ đúng nhưng thiếu cặp ngoặc. Vùng mới có trạng thái `blocked_source`, `review_only`, không tự dịch và không tự xóa. Số tiêu đề tìm thấy tăng không đồng nghĩa giảm số vùng phải duyệt. Chưa nghiệm thu trên bộ truyện khác.

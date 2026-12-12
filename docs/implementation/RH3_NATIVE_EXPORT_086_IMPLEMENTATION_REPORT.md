# RH3 · Native Export 086 Implementation Report

**Review mới nhất · 11/12/2026.** Bản sửa đã qua kiểm descriptor và repair trên Photoshop 26.11.7. Phần bên dưới ghi lượt build/Gate 3/3 và patch lịch sử trước review. Để review hoặc rollback working tree hiện tại, dùng patch 086 mới (`work/review_086_p5_dec11/native-export-086.patch`) và [biên bản tiếp quản](../research/v5/IMPLEMENTATION_HANDOFF.md#review-cuối-ngày-11122026). Kết quả native mới (`work/review_086_p5_dec11/native-result.json`)

**Ứng viên nghiệm thu kỹ thuật trên các fixture đã thử, chờ review mã nguồn.** Phạm vi độc lập với P5 trên 14be67a43c6e43a4a6ef2f785c2a2745d1f1a0f2. Fixture Vol 27/086 grayscale 8-bit, 3000×4320, 300 DPI, giữ mapping, clean, font, PDF settings và các điều kiện Output Integrity Gate hiện hành. [Test plan đã duyệt](../plans/RH3_NATIVE_EXPORT_086_BUGFIX_TEST_PLAN.md)

## Tách nguyên nhân

| Phép thử Photoshop native | Kết quả quan sát |
|---|---|
| Direct RGB descriptor, Outside, 4 px trên B002 và B003 | Tái lập Save a Copy −1 cả đích và temp retry. Photoshop nhận effect, đọc lại color class grayscale, mức trắng 0, kích thước 4 px. |
| Giữ viền riêng B002 hoặc riêng B003 | B002 lưu và mở lại được. B003 một mình tái lập lỗi. |
| Cùng RGB descriptor nhưng target ID tường minh của layer chữ | Còn lỗi. |
| Descriptor gửi trực tiếp class grayscale, giá trị thử 0 và 100 | Photoshop từ chối việc ghi effect. PDF lưu vì không có viền, nên loại khỏi nghiệm thu. |
| Direct FrFX ở 3,99 hoặc 3,5 px, thử multi-effect 4 px | 3,99 và multi-effect lỗi. 3,5 lưu được nhưng canvas có 20.770 pixel đổi, biên độ tối đa 6 mức xám. |
| FrFX 4 px trên nhóm Normal riêng theo từng layer | PDF lưu, mở lại với sáu text layer. Composite trước save đồng nhất từng pixel với đường direct 4 px. |

Yếu tố tái lập là đường serialize viền gắn trực tiếp lên text B003 trong tài liệu grayscale cụ thể. Thiếu bằng chứng về nguyên nhân nội bộ của Adobe hay nguyên nhân lịch sử 115.jpg Vol 34. Ma trận tách B002/B003 (`work/native_086_probe_14be67a/observations.json`) · Ma trận biến thể (`work/native_086_variants_14be67a/observations.json`)

## Giải pháp và phạm vi

Với art-inpaint trên tài liệu giữ grayscale, đặt cùng viền trắng native vào nhóm Normal ở vị trí của layer chữ. Chữ nằm trong nhóm và vẫn là native text. Effect của nhóm đi theo nội dung và hình học con. Khi relayout, bản sửa dùng lại nhóm. Nếu style đã đặt viền riêng lên chữ, tắt viền đó để tương phản art-inpaint giữ quy tắc trước đây. Khi tạo effect thất bại, trả layer về nhóm cũ nếu có thể, dọn nhóm trống và giữ chương grayscale ở trạng thái chưa xuất. Nếu draft cần ẩn chữ, di chuyển nhóm viền cùng text vào vùng review. RGB hoặc output được chủ động chuyển mode giữ đường direct hiện hành. PDF options, editable export retry, sidecar và receipt verification giữ nguyên.

[Lời gọi build và relayout](../../Photoshop_Typeset.jsx) · [Native effect helper](../../scripts/core.jsxinc) · [Tests effect, relayout và failure](../../tests/test_chapter_output_names.js) · [Tests chữ ẩn](../../tests/test_clean_visibility.js)

## Save, reopen, receipt và đối chứng

**086 đạt 3/3 lượt build, save trực tiếp, native reopen và publish với receipt verified trong ba sandbox riêng.** Mỗi PDF chứa đúng sáu layer chữ editable. Hai nhóm của B002 và B003 đều giữ stroke Outside, trắng, opacity 100%, kích thước 4 px. Trên toàn bộ 3000×4320 pixel, composite trước save và sau reopen khớp canvas baseline có viền ở cả ba lượt. Ba PDF đối chứng 023/B001, 048/B001 và 111/B006 cũng qua Gate. Composite khi mở lại từng trang khớp pixel với PDF baseline dùng effect trực tiếp. Kết quả native theo lượt (`work/native_086_implementation_14be67a/native-summary.json`) · So pixel ba đối chứng (`work/native_086_implementation_14be67a/control-pixel-comparison.json`) · Đọc lại receipt (`work/native_086_implementation_14be67a/receipt-reinspect.json`)

Trên bản sao của 086, sửa nội dung B003 từ 123 thành 128 ký tự, đổi font từ MTOAstroCity-Regular sang 000SamaritanTB và dịch layer 12 px ngang, 8 px dọc. Photoshop giữ cùng group ID, layer chữ và stroke 4 px sau lưu/mở lại. Thử thêm style stroke đen 2 px rồi chuyển về viền native của nhóm. Stroke trực tiếp của chữ bị tắt, stroke trắng của nhóm vẫn hoạt động. Cả hai PDF sau sửa có 0 pixel khác giữa canvas trước save và sau reopen. Phép thử là sửa tay trong sandbox. Mốc này chưa có đánh giá readability độc lập của editor. Ảnh đối chiếu 086 (`work/native_086_implementation_14be67a/086-stroke-native-comparison.png`)

| Cửa sổ CPU | Thời gian | Peak Photoshop / worker RSS (MiB) | Swap host đầu → cuối (MiB) |
|---|---:|---:|---:|
| 086, 111, 023 và hai lượt lưu edit | 131,401 s | 1.745,7 / 2.482,7 | 5.082,19 → 5.639,31 |
| 086 và 048 | 98,646 s | 1.662,2 / 3.524,4 | 5.639,31 → 5.575,31 |
| 086 | 54,406 s | 2.863,4 / 2.203,6 | 5.575,31 → 5.543,31 |

Các arm dùng cùng runtime CPU, một worker, P7 tắt. Nhóm effect thêm một LayerSet cho mỗi vùng art-inpaint cần viền trên đường PDF editable grayscale. Bản PDF 086 có thêm hai nhóm. Không phát sinh thêm text layer. Native trên Windows và các phiên bản Photoshop khác chưa được kiểm. Trong lượt chẩn đoán đầu, helper trích ID nhóm đọc thiếu ID từ tên layer. Đã đọc lại PDF đã publish và xác nhận B002/B003 bằng Photoshop, đồng thời sửa helper trước lượt 2 và 3. Gate dùng bộ kiểm layer và contents hiện hành xuyên suốt.

Targeted tests cho save, failure rollback, relayout và Gate đạt. Full suite cuối đạt **615 test Python và 36 script JS**. Lượt JS đầu phát hiện mock H0 còn gọi tên helper cũ. Cập nhật mock và chạy lại toàn suite, giữ nguyên các assertion kiểm phục hồi layer và không gọi approval RPC. Python regression (`work/p5_implementation_14be67a/full-python.log`) · JS regression (`work/native_086_implementation_14be67a/full-js.log`)

## Điều kiện khi rà soát mã nguồn

Helper nhận diện nhóm viền hiện hữu theo tên. Khi relayout trong nhóm đó, helper giữ effect của nhóm do designer có thể đã chỉnh. Mock JS tái lập trường hợp nhóm vẫn đúng tên nhưng stroke đã bị xóa. Helper trả thành công mà không ghi lại stroke. Vì thế kết quả 3/3 chỉ bao phủ tài liệu có nhóm viền như đã tạo và các thao tác sửa chữ, font, vị trí đã thử. Việc phát hiện viền đã bị người dùng sửa hoặc xóa trước relayout còn mở. [Helper nhận diện nhóm](../../scripts/core.jsxinc) · Kết quả mock riêng (`work/p5_review_14be67a/086-existing-group.json`)

## Review và rollback

Bản sửa gồm Photoshop_Typeset.jsx, scripts/core.jsxinc, tests/test_chapter_output_names.js, tests/test_clean_visibility.js và tests/test_h0_review_intent.js. Đã thử áp patch vào năm file lấy từ baseline và rollback trong thư mục tạm. Kết quả sau rollback trùng baseline từng byte. Khi cây chưa có sửa mới trên năm file này, chạy lệnh kiểm tra rồi lệnh rollback riêng. Native export 086 patch (`work/native_086_implementation_14be67a/native-export-086.patch`) · Kiểm tra rollback với P5 opt-in (`work/p5_review_14be67a/rollback-matrix.json`)

SHA-256 của patch là `c7b49b185e0e308d2a4dd96a83ab94913d637801f69d6caec83b92f4fe2388f2`. Diff trùng từng byte với bản đã chạy Photoshop. Bốn script JS targeted cũng đạt khi chỉ có patch 086 trên baseline sạch.

    git apply -R --check work/native_086_implementation_14be67a/native-export-086.patch
    git apply -R work/native_086_implementation_14be67a/native-export-086.patch

Lỗi 115.jpg Vol 34 giữ trạng thái chưa tái lập. Vol 27 chưa chạy lại toàn phần.

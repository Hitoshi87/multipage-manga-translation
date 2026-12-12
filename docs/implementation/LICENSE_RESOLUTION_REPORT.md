# License Resolution Audit · model phân đoạn bóng thoại

**Quyền sử dụng thương mại: UNRESOLVED. Quyền phân phối lại: UNRESOLVED.**

**Quyết định ngày 10/12/2026.** Giữ bản balloon hiện tại trong phạm vi nghiên cứu và kiểm thử được phép. Chưa đủ căn cứ để phê duyệt thương mại, dịch vụ cho khách hàng hoặc phân phối lại bản weight đang dùng. Có thể định danh chính xác bản ONNX. Chuỗi quyền từ dữ liệu huấn luyện, base model và người fine-tune đến người xuất ONNX còn thiếu xác nhận. RH1 chỉ nghiệm thu tính toàn vẹn source bundle.

## Định danh và lịch sử

| Artifact | Bằng chứng đã đối chiếu |
|---|---|
| File MMT thực sự chạy | `models/balloon.onnx`, 12.465.247 byte, SHA-256 `88b84105ad2faec516fd164a2783fa6b6007dfd6ab07aa90e92b0241e51ea4cf`. File trong cache khớp manifest. Git blob tính từ file là `4bf7ebcc934649ceff631d676c832d5632c636e4`, khớp entry `manga_models/bubble.onnx` trong tree exporter tại revision ghim `1397af38e3464cdf4931c705857b8bef015030dc` ngày 05/10/2026. [Manifest MMT](../../models/manifest.json) · [Tree của exporter](https://github.com/igun997/manga-translator/tree/1397af38e3464cdf4931c705857b8bef015030dc/manga_models) |
| Checkpoint được exporter nêu | NOTICE ghi xuất từ `best.pt`, cố định input 1600×1600 và opset. HF thêm checkpoint ở `95b147cb20919c81751b9905a6a3d06ef5c9060a` ngày 29/12/2025. Git history của path chỉ có lần thêm này. LFS pointer hiện tại ghi 12.003.405 byte, OID SHA-256 `4028152940f7c910f40192f46ede3b3f6c7129e5c76849c324d3564f8ac50198`. OID đọc từ pointer. Exporter không ghim SHA đầu vào và chưa tái tạo export từ checkpoint. [best.pt tại revision tải lên](https://huggingface.co/huyvux3005/manga109-segmentation-bubble/blob/95b147cb20919c81751b9905a6a3d06ef5c9060a/best.pt) · [NOTICE exporter](https://github.com/igun997/manga-translator/blob/1397af38e3464cdf4931c705857b8bef015030dc/manga_models/NOTICE) |
| Thay đổi điều khoản công bố | Parent `f9a4108c4955136a810e5e92207972f3fb3a65fd` có metadata Apache-2.0. Ngày 06/11/2026 09:05:38 UTC, `a8625c8cadd43a75c66b2e62d9e4c97ff67c29cc` chỉ sửa một dòng YAML thành CC BY-NC 4.0. Phần License trong thân README vẫn ghi Apache-2.0. Tree revision này không có LICENSE độc lập ở root. Commit giữ nguyên blob weight. [Lịch sử chính thức](https://huggingface.co/huyvux3005/manga109-segmentation-bubble/commits/main) · [Diff a8625c8](https://huggingface.co/huyvux3005/manga109-segmentation-bubble/commit/a8625c8cadd43a75c66b2e62d9e4c97ff67c29cc) · [Model card tại revision đã kiểm](https://huggingface.co/huyvux3005/manga109-segmentation-bubble/blob/a8625c8cadd43a75c66b2e62d9e4c97ff67c29cc/README.md) |
| Metadata bên trong ONNX | ONNX Runtime mở chính file đã xác minh và trả về trường `license` là `AGPL-3.0 License (https://ultralytics.com/license)`. Đây là khai báo thứ ba cần giải quyết dù NOTICE exporter và [NOTICE MMT](../../models/NOTICE.md) dẫn Apache-2.0. Kết quả đọc model metadata (`work/rh2_fresh_899a184/evidence/cpu-fallback.json`) |

Export có trước lần sửa metadata. Một grant Apache-2.0 hợp lệ có điều khoản vĩnh viễn và không thể thu hồi đối với quyền tác giả trong phạm vi người cấp có quyền cấp. Lịch sử Git xác lập nội dung công bố từng thời điểm. Để dựa vào grant cũ cho bản MMT cần biết ai có quyền cấp, artifact được cấp và căn cứ tiếp nhận. Hiện chưa có hồ sơ xác nhận đủ ba điểm. [Apache-2.0 §§2, 4](https://www.apache.org/licenses/LICENSE-2.0)

## Quyền theo từng thành phần

| Thành phần | Quyền công bố và khoảng trống ảnh hưởng đến MMT |
|---|---|
| Weight fine-tune | CC BY-NC 4.0 cho sao chép, chia sẻ và chuyển thể trong phạm vi phi thương mại đối với quyền được cấp. Khi chia sẻ cần giữ ghi công, thông tin giấy phép, đánh dấu thay đổi. Thân card và bản export lại nêu Apache-2.0. Cần tác giả làm rõ bằng văn bản grant áp dụng cho đúng OID, cho export trước 06/11 và cho kênh phân phối dự kiến. [Model card](https://huggingface.co/huyvux3005/manga109-segmentation-bubble) · [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/legalcode.en) |
| YOLO11n-seg pretrained và phần mềm huấn luyện | `args.yaml` xác nhận `yolo11n-seg.pt`, `pretrained: true`. Ultralytics công bố AGPL-3.0 và phương án Enterprise cho ứng dụng proprietary, gồm triển khai model đã huấn luyện. AGPL cho phép hoạt động thương mại khi đáp ứng nghĩa vụ áp dụng, gồm cung cấp corresponding source trong các trường hợp conveyance và tương tác từ xa với bản sửa đổi theo §13. Cần xác định phạm vi tác phẩm, cách tích hợp và điều khoản Enterprise cụ thể nếu định giữ sản phẩm đóng. Chưa có bằng chứng hợp đồng bao phủ MMT và checkpoint này. [Training args](https://huggingface.co/huyvux3005/manga109-segmentation-bubble/blob/a8625c8cadd43a75c66b2e62d9e4c97ff67c29cc/args.yaml) · [Ultralytics](https://www.ultralytics.com/license) · [AGPL-3.0](https://www.gnu.org/licenses/agpl-3.0.en.html) |
| Export, runtime và backend | Exporter đặt Apache-2.0 cạnh weight và MIT cho code riêng. MMT chạy ONNX Runtime (MIT), có thể dùng CoreML provider của ORT và framework của Apple. Nếu phân phối runtime binary cần giữ notices cho bản build và thành phần kèm. Đổi định dạng ONNX/CoreML, compile cache hoặc cho người dùng tự tải chỉ thay cách giao nhận/thực thi. Các quyền liên quan đến weight và dữ liệu vẫn cần được giải quyết riêng. [NOTICE exporter](https://github.com/igun997/manga-translator/blob/1397af38e3464cdf4931c705857b8bef015030dc/manga_models/NOTICE) · [ONNX Runtime LICENSE](https://github.com/microsoft/onnxruntime/blob/main/LICENSE) |
| Ảnh Manga109 | Bộ đầy đủ 109 volume giới hạn mục đích học thuật của tổ chức phi thương mại và cấm chuyển giao dữ liệu cho bên thứ ba. Manga109-s gồm 87 volume có quyền khai thác một số kết quả nghiên cứu thương mại theo điều kiện riêng. Card của model dẫn Manga109, chưa có danh sách volume chứng minh chỉ dùng tập -s. Cần tách quyền đối với ảnh, kết quả huấn luyện và weight. Điều khoản về ảnh tự nó chưa kết luận quyền với mọi weight suy ra từ ảnh. [Manga109](https://huggingface.co/datasets/hal-utokyo/Manga109) · [Manga109-s](https://huggingface.co/datasets/hal-utokyo/Manga109-s) |
| Nhãn MS92/MangaSegmentation | Card cho phép dùng ảnh trong bộ chú thích cho mục đích học thuật và thương mại với credit “Copyrighted by Minshan Xie” khi xuất bản, sao chép, phân phối hoặc phái sinh. Bộ dữ liệu có gate và dẫn license đầy đủ. Audit dùng phần công khai. Cần đối chiếu điều khoản chi tiết và bộ ảnh manga nền riêng. [Dataset card của tác giả](https://huggingface.co/datasets/MS92/MangaSegmentation) |

## Quyết định theo cách sử dụng

| Cách dùng | Quyết định cho bản MMT đang review |
|---|---|
| Cá nhân, local | Xét mục đích thực tế. Thử kỹ thuật riêng bằng input tổng hợp phù hợp với mục đích đánh giá phi thương mại nếu quyền nhận bản sao hợp lệ. Công việc nhận tiền do một cá nhân thực hiện vẫn cần xét thương mại. |
| Nghiên cứu phi thương mại | Có cơ sở từ metadata CC BY-NC cho phần quyền tác giả model có thể cấp. Ghi nguồn, revision và điều kiện. Muốn dùng chính ảnh huấn luyện phải thỏa điều kiện độc lập của từng dataset. |
| Thương mại, nội bộ doanh nghiệp, SaaS hoặc giao khách hàng | Chưa duyệt. Làm rõ NC và grant lịch sử, phạm vi quyền Ultralytics hoặc văn bản Enterprise phù hợp, quyền về training input và đầu ra. Mua Enterprise riêng chỉ giải quyết các quyền Ultralytics có thể cấp. |
| Phân phối lại weight, kể cả miễn phí | Chưa duyệt mirror, đóng installer hoặc gửi checkpoint cho khách. Đối chiếu quyền của từng bên và lập bộ notice tương ứng, gồm credit, license, thay đổi do export và nghĩa vụ source nếu áp dụng. Miễn phí tải xuống chưa đủ để xác định mục đích phi thương mại. |
| Phân phối source-only RH1 | ZIP không mang weight. Manifest hiện dùng URL ghim; một lần chạy setup có thể tải model. Quyền phân phối code MMT, quyền tải và quyền sử dụng model là các quyết định riêng của chủ dự án. |

## Hướng thay thế đã khảo sát

| Ứng viên | Căn cứ và phép kiểm cần có trước khi chọn |
|---|---|
| Segment Anything (SAM ViT-B) | Meta công bố model và code theo Apache-2.0, dataset SA-1B có thỏa thuận riêng. Nhận hộp hoặc điểm gợi ý để tạo mask. Cần đầu vào định vị bóng, đo đường biên đuôi bóng, RAM và độ trễ trên Apple Silicon. Xác nhận hash và notices của checkpoint nếu đưa vào thử nghiệm. [Kho chính thức, mục License](https://github.com/facebookresearch/segment-anything#license) |
| ogkalu/comic-text-and-bubble-detector | Model card ghi Apache-2.0, RT-DETR-v2 r50vd, khoảng 11.000 ảnh huấn luyện và ba lớp detection. Trả bounding box, có thể cấp prompt cho SAM; quyền dữ liệu fine-tune và nguồn base checkpoint vẫn cần xác minh. Có thể so tọa độ từ luồng text detector sẵn có trước khi cân nhắc thêm dependency. [Model card](https://huggingface.co/ogkalu/comic-text-and-bubble-detector) |

Hai ứng viên ở mức khảo sát tài liệu. Để đóng vấn đề cho weight hiện tại, chủ dự án cần văn bản gắn với hai digest trên từ người fine-tune/exporter, phạm vi quyền của Ultralytics và bằng chứng về corpus huấn luyện. Nếu các quyền đó vẫn chưa rõ, phương án thay thế cần qua kiểm tra quyền trước khi benchmark trên hình được phép dùng. Audit không sửa NOTICE, model manifest, model production hoặc giấy phép MMT.

## Phương án xin xác nhận từ người phát hành

Chủ dự án có thể mở một Discussion ở kho checkpoint hoặc dùng kênh liên hệ công khai do chính tác giả chỉ định. Chỉ gửi nhận dạng artifact công khai. Không cần đính kèm weight, ảnh manga, đường dẫn local hoặc tài liệu nội bộ. Đây là nội dung đề xuất để chủ dự án duyệt, chưa gửi. [Kho checkpoint](https://huggingface.co/huyvux3005/manga109-segmentation-bubble)

> We are verifying permissions for your balloon segmentation checkpoint. The HF upload revision is 95b147cb20919c81751b9905a6a3d06ef5c9060a. The best.pt LFS SHA-256 is 4028152940f7c910f40192f46ede3b3f6c7129e5c76849c324d3564f8ac50198. The ONNX export in igun997/manga-translator at 1397af38e3464cdf4931c705857b8bef015030dc has SHA-256 88b84105ad2faec516fd164a2783fa6b6007dfd6ab07aa90e92b0241e51ea4cf.
>
> Which grant covers your checkpoint and conversions of those weights? Does the metadata change at a8625c8 apply to earlier recipients or to that earlier export? Please distinguish private non-commercial research, internal commercial inference, customer-facing paid services, and redistribution of original or converted weights. Could you identify the base-weight grant, training dataset editions, any separate permissions, required notices, and the parties we should contact for rights you cannot grant? A revision-specific LICENSE or signed clarification would let us retain an auditable record.

Lưu nguyên văn phản hồi, ngày, người trả lời và permalink cùng hai digest. Xin exporter xác nhận riêng digest đầu vào và thông tin export. Đối chiếu với điều khoản base model và chủ dữ liệu cho từng mục đích. Nếu tác giả chỉ làm rõ phần fine-tune, giữ UNRESOLVED cho những quyền còn thiếu. Chủ dự án quyết định phạm vi cho phép sau khi xem các xác nhận.

## Thiết kế benchmark thay thế · chờ duyệt trước khi tải

| Nhánh | Đầu vào, đầu ra và đối chứng công bằng |
|---|---|
| Balloon hiện tại | Trên corpus nghiên cứu có quyền, giữ revision, ngưỡng và tiền xử lý cố định. Lưu box suy từ mask và mask gốc để so theo từng nhiệm vụ. |
| ogkalu RT-DETR-v2 | Chấm detection lớp bubble trên cùng trang với box tham chiếu. Khóa quy tắc ghép một-một, IoU ≥0,50; báo TP/FP/FN, precision, recall và bóng bị gộp. Mask không thuộc đầu ra của detector. |
| SAM ViT-B | Chấm khả năng tạo mask khi đưa cùng một box tham chiếu cho mỗi instance; báo đây là phép đo có prompt chuẩn. Sau đó cấp box thật từ RT-DETR để đo pipeline tự động, tính cả bóng bị detector bỏ sót, mask thừa và chi phí cả hai model. |

Trước khi chạy, xác minh license và ghim revision/SHA của từng checkpoint, xin duyệt tải và ngân sách máy. Chọn corpus có quyền sử dụng và nhãn box/mask độc lập, tách trang phát triển với tập xác nhận riêng theo volume, loại P2 Pilot, Phase 1B và split held-out hiện tại. Ghi số trang, số bóng và các nhóm bóng sát nhau, đuôi mảnh, bóng hở, nền trame, chữ ngoài bóng. Khóa cấu hình, quy tắc ghép và ngưỡng quyết định trước khi mở tập xác nhận.

Ở nhiệm vụ mask, báo IoU theo instance, boundary F1 với dung sai pixel chốt theo độ phân giải gốc, lỗi đứt đuôi, tràn sang nét vẽ và tỉ lệ bỏ sót trên toàn bộ nhãn. Đo thời gian cold/warm, peak RSS, dung lượng weight và cache trên cùng máy/backend, chạy tuần tự. Ghi riêng công sức cấp prompt, chấm mù lỗi biên nếu có người đánh giá. Đưa bảng chất lượng, chi phí và tình trạng quyền cho chủ dự án quyết định. Hiện chưa có số đo so sánh hoặc quyết định thay model.

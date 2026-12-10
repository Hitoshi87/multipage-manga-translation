# MMT · Quy trình đánh giá dành cho editor

Mở các file ở workspace gốc chứa `work/` và chọn project sandbox khi Photoshop cần đường dẫn đích. Giữ cùng gói chấm, lưu tiến độ ngoài source ZIP và ghi lại ngày, người chấm, SHA nhánh trước mỗi phiên.

| Gói | Mở ở đâu | Số lượng |
|---|---|---:|
| P2 | Photoshop → `Photoshop_Typeset.jsx` → **Nhập sửa tay…** → `work/p2_pilot_25_sandbox/pilot_batch_25.json` | 25 mục |
| Phase 1B | Mở `work/translation_v4_phase1b_dev/editor/index.html` trong cùng một profile trình duyệt | 120 bóng |
| P6 | Mở `work/final-integration/editor-development/review.html` | 8 đề xuất, 11 ca context |
| P8 | Mở `work/final-integration/editor-development/p8.html` | 2 cặp candidate và danh sách unmatched |

## P2 và Phase 1B

P2 chia 20 candidate và 5 conflict. Xem OCR, ảnh và region/revision trước khi chọn **Duyệt nghĩa**, **Duyệt lettering**, **Chỉ ghi nhận** hoặc **Bỏ qua**. Giữ conflict chưa rõ và đối soát biên nhận cuối phiên.

Phase 1B dùng HTML offline sẵn có. Bắt đầu, sửa phương án mù đầu, **Chốt bản sửa**, ghi lỗi A/B riêng, chọn A/B hoặc **Ngang nhau** rồi xác nhận. Tạm dừng khi nghỉ và **Xuất tiến độ JSON** trước khi đổi máy hoặc đường dẫn. Duy trì seed và mapping A/B. Tập 116 held-out giữ niêm phong. [Hướng dẫn công cụ gốc](https://github.com/Hitoshi87/multipage-manga-translation/blob/08ce32f14f6e1ef1dc8c68fc208272555f070222/tools/phase1b/README.md)

## P6

Bộ development nguyên bản có hai tập kể chuyện ngắn, với các ca tên, bí danh, thuật ngữ, quan hệ, hai chiều xưng hô, đổi cách gọi, vai chưa rõ, dữ kiện biết từ tập trước và dữ kiện chưa hé lộ. Trình review hiển thị các fact dự kiến cùng ảnh, OCR và provenance. Nhãn editor thật bắt đầu từ đây.

Từ checkout RC chạy bằng Python có dependency của dự án. `PACK` là đường dẫn thư mục `editor-development` có `development.json`; dùng bản sao riêng cho mỗi đợt chấm.

```sh
python -m tools.rc_editor "$PACK" memory review-next.html
python -m tools.rc_editor "$PACK" decide edit mio-captain --editor "<tên editor>" \
  --revision "<revision ở đầu trang>" --value "<cách xưng hô đã đối chiếu>"
python -m tools.rc_editor "$PACK" memory review-edited.html
```

Sửa thời điểm bằng `--known-at`, `--valid-from`, `--valid-until` ở dạng `volume:chapter:page`. Dùng `accept`, `reject` hay `revoke` thay `edit` khi quyết định tương ứng. Mỗi quyết định dùng revision của trang mới nhất; nếu báo stale, xuất lại review với tên mới rồi đánh giá lại evidence. Đường P2 tiếp tục sở hữu duyệt bản dịch/lettering. Chuyển fact từ một chỉnh sửa P2 vẫn cần editor đối chiếu provenance và duyệt riêng.

Để chuẩn bị Causal/Exact sau khi có quyết định, chạy `python -m tools.rc_editor "$PACK" benchmark review-round.json`. JSON có context A–D và source/memory revision. CSV cùng tên có cột lỗi tên, thuật ngữ, xưng hô, bỏ sót, thêm sai, độ đúng nghĩa, tự nhiên, future leakage, token và thời gian sửa. Điền khi có response khớp input/model/prompt và nhãn thật. Dùng tokenizer tương ứng hoặc usage provider để tính token overhead. D còn MODEL_REQUIRED. Với dữ liệu thật dùng bản sao có quyền, ghi provenance và giữ ngoài P2, Phase 1B và held-out.

## P8

Mở từng cặp ở `p8.html` để đối chiếu ảnh hai phía, OCR, vùng, revision và score. `p8.json` giữ candidate ID, revision, unmatched và cờ split/merge. Ghi nhãn trong `p8-editor-labels.csv` với đúng/sai/chưa rõ. `p8-authored-controls.json` là đối chứng tổng hợp; tách khỏi phiếu editor.

Để hoàn thành P8 trên dữ liệu thật, cung cấp bản sao nguồn và bản sao tham chiếu được phép dùng, series/edition, cặp trang cha đã đối chiếu, ảnh/crop, OCR cùng region ID và revision, nhãn cho ca unmatched hoặc split/merge. Theo schema mẫu `development.json`, khai báo `reference_edition`, `reference_parent_pairs` và cùng trường `reference_parent` ở các nguồn được đưa vào chạy. Chạy `python -m tools.rc_editor "$PACK" reference p8-round.html` để tạo hàng chờ mới. Khi P2 chưa có bridge cho P8, dùng hàng chờ này để chấm trước khi cân nhắc nhập sửa tay. Không dùng candidate làm lệnh duyệt P2 hay làm fact approved.

Bộ demo có thể tạo lại bằng `python -m scripts.prepare_rc_editor_demo <thư-mục-mới>`, sau đó chạy `python -m tools.rc_editor <thư-mục-mới> init`. Bản đang chuẩn bị có tất cả fact ở proposed. Quá trình này không cần server, model hay API.

# RH3 · Audit các trang Vol 27 cần can thiệp

**Phạm vi.** Vol 27 đã đi qua 187 trang trong Stage-boundary Replay. Checkpoint giữ lại 77 trang. Audit vùng dưới đây tập trung vào 76 trang có chặn clean/layout. Trang 086 được điều tra riêng ở bước save. Dữ liệu audit chỉ đọc archive và phát lại trong sandbox. [Kết quả gate](RH3_IMPLEMENTATION_REPORT.md) · [Lỗi save native](RH3_NATIVE_EXPORT_FAILURE_REPORT.md)

## Mẫu số

| Tập | Trang | Vùng bắt buộc theo preflight |
|---|---:|---:|
| Verified PDF/sidecar có chữ native | 89 | 440 |
| Verified pass-through | **21** | 0 |
| Pending clean/layout | 76 | 521 |
| Pending Save a Copy `086.jpeg` | 1 | 6 |
| **Tổng** | **187** | **967** |

**Cả 21 trang pass-through đều nằm trong 110 PDF verified.** 19 trang không có segment, 2 trang chỉ có vùng excluded. 527 vùng ở các trang pending là số vùng thuộc các trang chưa được công nhận. Ví dụ 086 có đủ sáu layer chữ trong document trước lệnh save. Trang bị giữ lại theo nguyên tắc cả artifact phải đủ điều kiện. Một trang có thể có nhiều vùng đã thành công và một vùng bị chặn.

## Bằng chứng và quy tắc phân loại

Ghép `verification-summary.json`, checkpoint native, manifest detection và sidecar archive theo page ID, region ID. Harness replay ghi `region_results` sau clean, các ID giữ chữ ẩn, clip vùng, lời giải thích lỗi native, font/min và kết quả dàn. Các trang được dựng native với bản dịch thật đã lưu. Với 76 trang audit, phép chẩn đoán dừng trước save. Evidence gồm 521 dòng vùng bắt buộc và một dòng cho mỗi trang.

- **Lịch sử và replay.** 76/76 trang có sidecar lịch sử. Có 39 vùng bị log archive đánh dấu manual/clean skipped hoặc layout fallback, thuộc 34 trang. Bảy trường typography kiểm tra ở sidecar cùng preset trên 76 trang. Trong 521 vùng, 488 trường text đầu vào ở sidecar khớp mapping hiện tại, 13 khác và 20 vắng mục sidecar. Bản lưu khác revision hoặc thiếu mục giảm mức chắc chắn khi so hành vi cũ và mới.
- **Nhóm clean.** Tách chứng cứ thiếu mask/metadata, mask hoặc safety proof từ chối, route `review_only`, tranh/nét chưa phân loại được, và trường hợp báo applied nhưng phải giữ chữ ẩn do clip pixel. Markdown tổng hợp chỉ suy nguyên nhân tới mức mã cùng bằng chứng. Cờ `review_only` thể hiện chủ ý route của engine, không suy thành quyết định của editor hay nhãn SFX.
- **Nhóm layout.** Tách lỗi native với mã min-size khỏi lỗi geometry và lỗi chưa đủ chi tiết. Min lưu trong probe là options đầu vào cho lời gọi. Trong một số ca, native planner đã thử size exception trước khi ném lỗi ở đường fallback hiện hành. Không coi mọi cảnh báo size thấp là lỗi.
- **Kiểm false positive.** Lỗi clean hoặc layout tái lập trước check integrity là bằng chứng nguyên nhân đầu vào của gate. Chỉ quy false positive khi có layer sạch/hợp lệ theo policy mà gate chặn sai. So sidecar cũ và mới không đủ để xác lập regression nếu chưa có đối chứng revision/renderer và quyết định native.

Per-region CSV (`work/rh3_diagnostics_14be67a/manual-regions.csv`) · Per-page JSON và Pareto (`work/rh3_diagnostics_14be67a/manual-audit.json`) · Đối chiếu sidecar lịch sử (`work/rh3_diagnostics_14be67a/historical-comparison.json`) · Chẩn đoán native (`work/rh3_diagnostics_14be67a/observations.json`)

## Phạm vi theo roadmap gốc

| Phạm vi | Quyết định sau audit |
|---|---|
| **P5 · clean route và lý do sửa tay** | Bao phủ mask/proof, route review_only, ink clipping và độ an toàn hình vẽ. Dùng trước các vùng có đúng reason code và clip lặp lại, ví dụ 016 B002 có 1.716 pixel clip cả log cũ và replay mới. Đối chiếu ảnh, chứng minh nguyên nhân rồi thử sửa cục bộ. Giữ điều kiện an toàn nguyên trạng trong khi chưa có đối chứng. |
| **P4-B · profiling tạo layer chữ** | Dùng lại bộ đo P1 cho các ca min-size và chi phí đặt chữ. Tối ưu thời gian và cải thiện preflight là các mục tiêu có thể đo riêng. Việc xác nhận câu ngắn hơn hoặc khung phù hợp vẫn cần provenance và phê duyệt hiện hữu. P4-A giữ freeze. |
| **P9 · gom crop art_draft** | Chỉ mở nếu P5 truy nguyên việc chia crop hoặc infer là nguyên nhân ở một nhóm rõ. Dữ liệu swap toàn máy và sự tồn tại của art inpaint chưa đủ để mở P9. |
| **RH3 · lỗi PDF native** | Soát cách gắn viền art-inpaint bằng fixture 086 độc lập. Phép thử sửa nhỏ tiếp theo có thể nhắm cách dựng effect đó, giữ chức năng tương phản, sáu layer editable và chạy save/reopen trước khi áp dụng. |

Phạm vi ít rủi ro trước tiên là lưu đúng region ID, reason code, ink clip và layout fallback hiện có vào báo cáo pending. Dữ liệu đó phục vụ một tập P5 nhỏ có cơ hội tăng completion, ưu tiên vùng ink bị clip lặp lại và chứng minh sạch trước khi cho xuất. Với nhóm min-size, dùng preflight phát hiện sớm và đề nghị người dùng duyệt dòng/khung. Gate vẫn cần receipt và layer đủ điều kiện. [Roadmap gốc và các gói còn lại](../research/v5/REMAINING_WORK_INVENTORY.md)

## Pareto từ replay cả 76 trang

| Nhóm nguyên nhân | Trang | Vùng | Mức tác động | Khả năng xử lý |
|---|---:|---:|---|---|
| Mask bị clip vào phần ink | 33 | 38 | Cao | P5 tái lập trên crop. Chỉ tự xử lý sau khi xác minh mask và bảo toàn nét |
| Route review_only | 26 | 31 | Cao | Designer review theo policy. Có thể tự động phân hàng và cung cấp crop |
| Không vừa cỡ chữ tối thiểu | 21 | 23 | Cao | Có thể phát hiện trước bằng preflight. Duyệt câu ngắn hơn hoặc khung/style trước khi xuất |
| Mask hoặc bằng chứng clean bị từ chối | 7 | 9 | Cao | P5 phân tách proof và tác động ảnh. Giữ review ở vùng chưa đủ căn cứ |
| Nét tranh hay chữ chưa xác định | 2 | 2 | Cao | Designer xác định vùng. Giữ nét khi chưa chắc |
| Auto clean chưa được xác nhận | 1 | 1 | Cao | Lấy crop và lỗi proof trước khi thay xử lý |

Replay quan sát **521 vùng** trên **76 trang**. Có **100 vùng có nguyên nhân chặn**, trong đó **4 vùng được phân loại ở nhiều nhóm**. Số trang và vùng ở từng hàng dùng đếm distinct trong nhóm và có thể chồng lấp.

Trong các vùng chặn, **39** vùng đã có cờ manual/fallback trong checkpoint cũ, **35** vùng có clip trong log cũ và **76** vùng có cùng text đầu vào theo sidecar. Các nhóm này có thể giao nhau.

## Chỉ mục trang và region ID

| Trang | Vùng chặn theo nguyên nhân |
|---|---|
| 007.jpeg | Không vừa cỡ chữ tối thiểu `B005` |
| 010.jpeg | Route review_only `B001` · Không vừa cỡ chữ tối thiểu `B002` |
| 012.jpeg | Route review_only `B002 B005` · Nét tranh hay chữ chưa xác định `B006` |
| 013.jpeg | Mask hoặc bằng chứng clean bị từ chối `B001 B009` · Route review_only `B002` · Không vừa cỡ chữ tối thiểu `B002` |
| 016.jpeg | Mask bị clip vào phần ink `B002` |
| 021.jpeg | Route review_only `B003` |
| 024.jpeg | Không vừa cỡ chữ tối thiểu `B004` |
| 027.jpeg | Route review_only `B006 B009` · Mask hoặc bằng chứng clean bị từ chối `B007 B008` |
| 031.jpeg | Không vừa cỡ chữ tối thiểu `B002` |
| 032.jpeg | Mask hoặc bằng chứng clean bị từ chối `B003` |
| 033.jpeg | Route review_only `B005` |
| 034.jpeg | Mask bị clip vào phần ink `B005` |
| 035.jpeg | Route review_only `B002` |
| 037.jpeg | Route review_only `B004` |
| 038.jpeg | Mask bị clip vào phần ink `B008` |
| 040.jpeg | Không vừa cỡ chữ tối thiểu `B010` |
| 041.jpeg | Mask bị clip vào phần ink `B003` |
| 042.jpeg | Mask bị clip vào phần ink `B001` |
| 047.jpeg | Route review_only `B004` |
| 049.jpeg | Route review_only `B003` |
| 052.jpeg | Không vừa cỡ chữ tối thiểu `B001` |
| 053.jpeg | Route review_only `B004` |
| 054.jpeg | Không vừa cỡ chữ tối thiểu `B001` |
| 056.jpeg | Mask bị clip vào phần ink `B003 B006` · Không vừa cỡ chữ tối thiểu `B003 B004` |
| 060.jpeg | Mask bị clip vào phần ink `B009` |
| 065.jpeg | Mask bị clip vào phần ink `B003` |
| 069.jpeg | Mask bị clip vào phần ink `B004` |
| 071.jpeg | Route review_only `B004 B005` |
| 075.jpeg | Mask bị clip vào phần ink `B004` |
| 077.jpeg | Mask bị clip vào phần ink `B001` · Không vừa cỡ chữ tối thiểu `B001 B002` |
| 081.jpeg | Mask bị clip vào phần ink `B002` |
| 084.jpeg | Không vừa cỡ chữ tối thiểu `B002` · Route review_only `B003 B004` |
| 090.jpeg | Route review_only `B004` |
| 091.jpeg | Không vừa cỡ chữ tối thiểu `B005` |
| 095.jpeg | Mask bị clip vào phần ink `B001` |
| 098.jpeg | Mask bị clip vào phần ink `B002` |
| 099.jpeg | Không vừa cỡ chữ tối thiểu `B008` |
| 101.jpeg | Không vừa cỡ chữ tối thiểu `B002` · Route review_only `B004` |
| 102.jpeg | Mask bị clip vào phần ink `B002` |
| 105.jpeg | Mask bị clip vào phần ink `B002 B005` |
| 106.jpeg | Route review_only `B001` |
| 107.jpeg | Không vừa cỡ chữ tối thiểu `B008` |
| 109.jpeg | Mask bị clip vào phần ink `B004` |
| 110.jpeg | Không vừa cỡ chữ tối thiểu `B002` |
| 113.jpeg | Mask bị clip vào phần ink `B001 B002` |
| 115.jpeg | Mask bị clip vào phần ink `B004 B008` |
| 117.jpeg | Route review_only `B003` |
| 118.jpeg | Không vừa cỡ chữ tối thiểu `B003` |
| 122.jpeg | Route review_only `B005` · Mask bị clip vào phần ink `B006` |
| 123.jpeg | Mask bị clip vào phần ink `B006` |
| 126.jpeg | Auto clean chưa được xác nhận `B008` |
| 131.jpeg | Không vừa cỡ chữ tối thiểu `B004` · Mask bị clip vào phần ink `B010` |
| 133.jpeg | Mask bị clip vào phần ink `B002` |
| 134.jpeg | Route review_only `B007` |
| 137.jpeg | Route review_only `B003` |
| 140.jpeg | Mask bị clip vào phần ink `B001 B009` · Route review_only `B004` |
| 144.jpeg | Mask hoặc bằng chứng clean bị từ chối `B001` · Route review_only `B003` |
| 145.jpeg | Mask bị clip vào phần ink `B008` |
| 147.jpeg | Nét tranh hay chữ chưa xác định `B004` |
| 148.jpeg | Mask bị clip vào phần ink `B001` |
| 151.jpeg | Route review_only `B004` |
| 153.jpeg | Mask hoặc bằng chứng clean bị từ chối `B006` |
| 155.jpeg | Route review_only `B003` |
| 156.jpeg | Mask bị clip vào phần ink `B004` |
| 157.jpeg | Không vừa cỡ chữ tối thiểu `B006` |
| 160.jpeg | Mask bị clip vào phần ink `B008` |
| 165.jpeg | Mask bị clip vào phần ink `B002` |
| 166.jpeg | Mask bị clip vào phần ink `B005` |
| 167.jpeg | Mask bị clip vào phần ink `B001` |
| 168.jpeg | Không vừa cỡ chữ tối thiểu `B005` |
| 169.jpeg | Route review_only `B003 B004` |
| 178.jpeg | Mask hoặc bằng chứng clean bị từ chối `B001` |
| 180.jpeg | Mask hoặc bằng chứng clean bị từ chối `B002` |
| 182.jpeg | Mask bị clip vào phần ink `B004` |
| 183.jpeg | Mask bị clip vào phần ink `B004` |
| 184.jpeg | Route review_only `B004` · Không vừa cỡ chữ tối thiểu `B004` |

## Kết luận nghiệm thu audit

Cả **76/76** trang tái lập điểm giữ lại. Hầu hết thuộc đường clean và bảo vệ nét. Giới hạn dàn chữ là nhóm độc lập. Có **28 trang** chỉ có nguyên nhân ink clipping trong audit. Đây là tập tối đa để thiết kế đối chứng P5 trên nhóm này, chưa phải số trang có thể tự động giải phóng. Những trang có nhiều nguyên nhân cần đạt từng điều kiện riêng.

Không có ca tái lập cho thấy Gate từ chối một trang đã đạt đầy đủ clean/layout. Các nguyên nhân quan sát xuất hiện khi engine clean hoặc native lettering chạy, trước bước xác nhận output. 39 vùng trùng cờ manual/fallback đã có trong checkpoint cũ, 35 vùng trùng geometry clip lịch sử. Những vùng còn lại không mặc nhiên là regression mới hoặc lỗi cũ, vì log trước đây thiếu dấu vết hoặc điều kiện render/revision có khác biệt. Các nhóm thiếu/incompatible metadata, invalid contour thuần túy và lỗi native không thuộc min-size chưa được xác lập là nguyên nhân chặn riêng trong 76 trang. Có hai ca nét/tranh chưa xác định được và cần người kiểm ảnh, chưa có nhãn SFX được xác nhận.

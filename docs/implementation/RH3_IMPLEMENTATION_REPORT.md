# RH3 · Full-volume Reliability & Recovery

**10/12/2026 · RH3-A hoàn tất kiểm kê. Strict Provider Replay (tầng A) BLOCKED vì thiếu dữ liệu replay.** Baseline RH1 `899a184586922ffe7bbeeee50166e8b5573d8ddc`. Vol 34 có một lỗi save lịch sử và thiếu bản ghi gốc cho các bước gọi API bắt buộc. Các volume thay thế đã sàng lọc cũng chưa có đủ bằng chứng. Benchmark native toàn volume và các ca recovery native chưa thực chạy. [Test plan đã duyệt](../plans/RH3_FULL_VOLUME_RELIABILITY_TEST_PLAN.md)

## RH3-A · Đối soát Vol 34

| Kiểm tra | Kết quả |
|---|---|
| Nguồn, project và checkpoint | 181 ảnh có tên khớp 181 page ID duy nhất, 181 ordinal liên tục và 181 mục trong checkpoint. Manifest đọc được và tập ID vùng khớp project trên cả 181 trang. 181 hash `original.png` khớp `image_digest` lưu trong project. |
| JPEG nguồn và snapshot | Đã ghi SHA-256 từng JPEG hiện tại, manifest và PNG đã dùng để index. Project lịch sử chứa đường dẫn manifest, ordinal và hash PNG. 0/181 page có trường `source_jpeg` hoặc `source_snapshot` để chứng thực SHA JPEG lúc chạy. Liên kết JPEG → page ID dựa trên tên và ordinal. Hash JPEG hiện tại dùng khóa đầu vào lần thử tương lai. |
| 180 trang có PDF | Đủ 180 sidecar cùng basename. Đường dẫn manifest và PDF khớp checkpoint ở cả 180 mục draft. 180/180 PDF có header và EOF marker cơ bản. 0 PDF hoặc sidecar mồ côi theo phép ghép tên. Sau giải mã tiền tố `$` của key sidecar theo JSX, 0 ID sidecar nằm ngoài manifest cùng trang. Kết quả này kiểm cấu trúc và danh tính file. Phép mở lại Photoshop và so cây layer thuộc RH3-E. |
| **Trang thiếu duy nhất** | **`115.jpg`, page ID `115.jpg`, ordinal 116.** Có manifest 3000×4320 với B001–B003. Cả ba bản dịch đã lưu trong nhóm `group_ea75ca1cbe984aa789f9dec5ada6563a`. Ảnh nguồn có dải sáng 0–255 và độ lệch chuẩn 88,93. Checkpoint ghi `failed` tại Save a Copy với `disk error (-1)`. PDF và sidecar đều vắng. Phân loại **lỗi xuất file**, đủ căn cứ loại trang trắng hoặc bỏ qua có chủ đích làm lời giải thích. Chưa xác định nguyên nhân hệ thống của mã lỗi. |
| Tính đầy đủ nội dung lịch sử | Có 20 trang không có segment và đều có PDF. Có 10 trang có `required > mapped` và sidecar rỗng. Các trang 170–177 thiếu kết quả cho 51 vùng do bốn nhóm thất bại. Hai trang 104–105 có tổng 17 vùng bắt buộc chưa ghép khi xuất, dù đã có kết quả trong project hiện tại. Mtime của hai PDF/sidecar khoảng 22:35 UTC ngày 08/12/2026, trước khi nhóm hoàn tất lúc 22:47 UTC. Đây là dấu hiệu file xuất cũ cần đối soát lại trong native, chưa kết luận cây layer hay nguyên nhân resume. |
| Revision và trạng thái dịch | 900/900 SHA-256 của JP hiệu lực khớp `source_revision` đã lưu. Các target nhóm đều qua predicate `same_source` hiện hành, có xét trạng thái auto-excluded theo contract. Trong 900 segment, 826 có result `needs_review`, 51 thuộc nhóm lỗi và 23 excluded ngoài nhóm. Project này có 0 `human_approved` và 0 bản ghi lettering trực tiếp trong result. Phép chứng minh bảo toàn sửa tay đã xác nhận cần bản sao có bằng chứng độc lập hoặc fixture thao tác native sau khi mở RH3-C. |

Manifest từng trang, checksum và từng revision (`work/rh3_preflight_899a184/vol34-pages.json`) · Kết quả tổng hợp (`work/rh3_preflight_899a184/vol34-summary.json`)

| Artifact | SHA-256 hoặc revision |
|---|---|
| Project `project_a8c2f99ac832319c.json` | `e937036f5a6a57a72b6559e73cc489b685ddf5d80a2161ef590561d64ffc53a4` |
| Checkpoint `draft_run_bd32640298e54e41984399742b2c8586.json` | `7ddd9dbe5b67673e8f1bf20dc3719194cfed1f0736b3405081cee88f7a34f97c` |
| Digest danh sách (page ID, SHA JPEG) theo ordinal, JSON nén | `39e32375d5a5e16ab023d08fcc7161ee3a54dbc7b996fe49e940e267735861c5` |
| Run, profile, compiled prompt | `run_bd32640298e54e41984399742b2c8586`, `973d340892be7e08703e3c75934891fa961ea0676d531dd444891d956d7ae85c`, `6661d91de762b163117fce6db417b0e1aa5e99cdf27ed2b00f313fd2bd9d97db` |
| JPEG `115.jpg` | `2eb451373c35f144ec423488439c1e8c13de8047293ec10d6de1909def3a1f68` |
| Manifest `115.jpg` tại `work/pages/1796770392986_12/manifest.json` | `2c428f6728880e8fadd18e0a3fae403a6c970a8b7f4e4084774b882809aba717` |
| `original.png` của trang 115 | `e68c0a7721f6898e5985236432b2dacd55ce0867d06f4d98d4930ce10a2092ee` |

## Coverage native và replay

| Stage | Bằng chứng lưu | Khả năng chạy RH3 |
|---|---|---|
| Mở ảnh, snapshot, detection và OCR local | 181 manifest có thời gian tổng scan. Đã xác nhận app Photoshop 26.11.7 hiện diện trên Mac arm64. | Có đường chạy bản địa với model local. Phải chạy lại trên bản sao mới để đo phần này. Thời gian scan tổng lịch sử chưa đủ để tính wall time hoặc phân rã từng model. |
| Vision OCR ảnh cận | Project còn output chuẩn hóa của 5 segment. Checkpoint có 85 mục lỗi `visual_ocr` gồm 80 lỗi JSON và 5 mục HTTP 402. Trong local bridge đã đối chiếu 85 cặp request/response cho operation này của project, không tìm thấy reply provider gốc hay trường latency. | Cần fixture gốc nếu stage phát sinh request. Output chuẩn hóa và phản hồi RPC không tái hiện phản hồi API. P3 có thể đổi eligibility khi chạy phiên bản hiện tại, nên số lỗi cũ không dự báo số request mới. |
| Draft dịch | 83/87 nhóm có raw text response, signature, target khớp và latency. Cả 83 raw response qua parser và validator hiện hành theo target lịch sử. | Có thể làm nguồn fixture sau khi xác minh replay khớp payload mới, profile và OCR/source revision. Chưa chứng minh một lượt chạy scan mới sinh cùng request. Bốn nhóm dưới đây thiếu cả response thành công và latency. |
| Integrated Review | 82 nhóm hoàn tất, 1 review fail có timing (`group_576a5e323f4141e9b64b9bbc928aee19`, trang 030–031), 4 nhóm chưa đến review. 83 nhóm có tổng thời gian stage và giá trị latency lưu trong metadata. Tìm được 0 raw review response trong project/draft/bridge đã kiểm. | Bắt buộc replay nếu giữ profile lịch sử `dialogue_review=true`. Project lưu kết quả đã chuẩn hóa và review metadata. Ngay cả 82 review thành công vẫn thiếu phản hồi gốc. Timing lưu trong metadata không chứng minh timeline từng retry. |
| Clean, layout P4-A, export, sidecar và checkpoint | 180 mục draft ghi engine xuất `art_draft`. Có cache/manifest và bản xuất lịch sử làm đối chiếu. | Có đường chạy local và Photoshop native. Cần chính mapping hợp lệ để đi từ scan tới export đủ chữ. Dùng bản dịch đã lưu có thể test riêng khâu export trên các trang đủ dữ liệu, phạm vi đó khác RH3-B đã duyệt. |

Các nhóm, page ID, timing, draft signature và SHA từng artifact (`work/rh3_preflight_899a184/vol34-replay-groups.json`) · Kiểm tra draft parser (`work/rh3_preflight_899a184/draft-validation.json`) · Bridge inventory (`work/rh3_preflight_899a184/bridge-inventory.json`)

| Nhóm thiếu draft, review và timing | Trang | Target | Bằng chứng |
|---|---|---|---|
| `group_b2dc6ee14abb45819b11fa64df75b1e2` | 170–171 | 12 | 3 attempt HTTP 402, 0 result |
| `group_18f9f8ef920c4c2f842086de0495541c` | 172–173 | 13 | 3 attempt HTTP 402, 0 result |
| `group_5eb8d4938b4e4301946824d4b942328d` | 174–175 | 18 | 3 attempt HTTP 402, 0 result |
| `group_abc57a669d9d4f5db272c6cf978caf5a` | 176–177 | 8 | 3 attempt HTTP 402, 0 result |

Trong 16 attempt draft/group có trạng thái fail của toàn run, 14 không có provider latency và cả 16 thiếu timing riêng draft/review. Lỗi HTTP 402 lịch sử chứng minh attempt đã lỗi. Dữ liệu đó phục vụ đối chiếu khi lên ca fault, không cung cấp nội dung thành công cho lượt sạch.

## Sàng lọc volume thay thế

| Ứng viên | Kết quả sàng lọc |
|---|---|
| Vol 27–30 | Project chính có 187, 190, 193 và 182 trang index. Có lần lượt 74, 80, 77 và 63 raw draft. Trong các project/draft đã kiểm chưa tìm thấy raw review. Đây là các ứng viên nguồn nếu tìm được artifact review thật ở nơi lưu khác. |
| Vol 31–33 | Có 88, 87 và 90 raw draft, thiếu bằng chứng raw review. Kế hoạch giữ các trang thuộc split đã khóa khỏi fixture RH3. |
| Vol 35 | 183 ảnh, project lịch sử mới index 30, có 10 nhóm draft và 27 PDF. |
| Vol 22–26 và 36–41 | Các project tìm thấy ở 23–26 gồm V3/legacy hoặc các run chỉ một phần/thiếu nhóm V4 và thiếu replay review. Chưa tìm thấy project dịch dưới Vol 22 hay 36–41 trong phạm vi thư mục đã kiểm. |

Chưa chọn volume thay thế vì chưa có ứng viên nào đạt điều kiện replay theo stage. Kiểm kê dùng project, draft cache và tên artifact local. Phạm vi kết luận giới hạn ở nguồn có thể kiểm tra trong lần audit này. Inventory các ứng viên (`work/rh3_preflight_899a184/alternate-volumes.json`)

## Trạng thái các lượt chạy tại mốc preflight ban đầu

| Hạng mục | Trạng thái |
|---|---|
| RH3-B · Full-volume benchmark | **BLOCKED** ở preflight. Chưa khởi chạy Photoshop hoặc worker cho lượt chuẩn, chưa đo thời gian toàn tập. |
| RH3-C · Fault/recovery | **CHƯA CHẠY** ở cả 12 hàng kế hoạch. Unattended, crash Photoshop, crash daemon, HTTP 402, timeout, memory pressure, thiếu đĩa, cancel, sửa tay, chống xuất trùng, stale/revision và cleanup đều chưa có kết quả RH3. Lỗi save/402 trên có nhãn lịch sử. |
| RH3-D · Telemetry | **CHƯA ĐO** wall time, stage timing của lượt mới, RSS hai tiến trình, pressure, swap delta, load/unload, disk/scratch, checkpoint frequency và recovery duration. Thiếu căn cứ kết luận RSS tăng theo số trang hoặc đề xuất đổi kiến trúc. |
| RH3-E · Integrity | Kiểm kê chỉ đọc thấy 180/181 trang có PDF và 10 mục `required > mapped`. Native editable layer, số layer, giữ sửa tay, skip stage qua resume, lỗi stale và cleanup cần bằng chứng từ lượt cô lập. |

**Điều kiện mở Strict Provider Replay.** Cần một volume có fixture raw draft/review và Vision cho các request phát sinh. Đối chiếu digest payload và revision trước khi bắt đầu. Lưu timing thật nếu mục tiêu gồm hiệu năng replay. Sau lượt chuẩn, dùng checkpoint riêng để thử recovery theo ma trận, đối soát ảnh/project/PDF/sidecar và layer native. Thiếu fixture giữ tầng A ở trạng thái BLOCKED. Các tầng khác có tiêu chí đầu vào riêng theo bản cập nhật bên dưới.

**Hai vấn đề cần xác minh độc lập sau khi có dữ liệu.** Dùng bản sao trang 115 để tái lập lỗi Save a Copy và phân biệt volume đích, temp/fallback và lỗi Photoshop. Dùng bản sao trang 104–105 để kiểm đường resume khi PDF/checkpoint có trước kết quả dịch, bao gồm trường hợp người dùng đã sửa layer. Nếu tái lập lỗi, hãy đặc tả tiêu chí phát hiện output stale và trạng thái cần biên tập trước khi đề xuất patch. Trang 170–177 cần dữ liệu dịch hợp lệ trước khi dùng làm chuẩn completeness.

## Tái lập RH3-A

Từ root repo trên macOS, dùng Python 3.12 có dependency dự án. Script đọc project, checkpoint và file được tham chiếu, xuất JSON tổng hợp trong work. Chạy mất thời gian vì băm khoảng 4 GiB artifact. Danh sách group chỉ lưu ID, số lượng, checksum và timing. Các bước bridge/alternate inventory thêm bằng chứng về phạm vi tìm được.

```sh
PYTHONPATH=. .venv/bin/python -B work/rh3_preflight_899a184/audit_vol34.py
```

Script kiểm kê (`work/rh3_preflight_899a184/audit_vol34.py`) · [Kế hoạch native, cô lập fault và telemetry](../plans/RH3_FULL_VOLUME_RELIABILITY_TEST_PLAN.md)

## Mở lại RH3 theo từng tầng · Output Integrity ưu tiên

- **A · Strict Provider Replay vẫn BLOCKED.** Giữ chuẩn fixture gốc có provenance và khớp payload/source revision.
- **B · Stage-boundary Replay đã kiểm kê.** Vol 34 có 173/181 trang đủ dữ liệu ở boundary, gồm các trang 104–105 và 115. Tám trang 170–177 thiếu 51 vùng. Vol 27 có 187 trang ứng viên, 967/967 vùng đủ draft và semantic theo metadata. Cần xác minh digest nguồn, phạm vi trang và tài nguyên trước lượt native. [Ma trận coverage](RH3_STAGE_BOUNDARY_REPLAY_COVERAGE.md)
- **C · Synthetic đã chạy phép kiểm nhỏ tại HEAD.** 5 probe Node VM và các test sẵn có xác nhận 402/ordered timeout chặn export, mapping thiếu vẫn có thể đến build, resume có thể skip output cũ theo số vùng và envelope. 5 tệp JS và 35 test Python offline đạt. Không có kết quả full-volume benchmark, native fault, RSS hay recovery duration mới. [Audit output và test evidence](RH3_OUTPUT_INTEGRITY_AUDIT.md)
- **Output Integrity Gate chờ review.** Ưu tiên đúng tập vùng bắt buộc, nhận dạng nguồn/mapping/artifact, xác minh sidecar và layer native, giữ file sửa tay khi reconcile. Đề xuất recorder opt-in riêng cho những lần chạy tương lai. [Test plan gate](../plans/RH3_OUTPUT_INTEGRITY_GATE_TEST_PLAN.md) · [Kế hoạch ba tầng](../plans/RH3_FULL_VOLUME_RELIABILITY_TEST_PLAN.md) · [Đề xuất recorder](../plans/RH3_API_REPLAY_RECORDER_PROPOSAL.md)

## Triển khai Output Integrity Gate

Guard được thêm vào luồng export/resume đang có. Mapping V4 trả thêm tập ID bắt buộc và digest dựa trên source/manifest/profile/prompt/segment version và text hiệu lực. SFX ngoài tập vùng và các loại excluded có chủ đích giữ chính sách hiện hữu. Trang có 0 vùng bắt buộc có thể đi qua dưới dạng pass-through. Preview giữ tên draft riêng. Chapter production chặn thiếu, sai, trùng ID và text rỗng trước build.

Exporter chapter save vào staging riêng, mở lại PDF/PSD bằng Photoshop để kiểm kích thước, text layer native và nội dung đã dàn. Trang còn fallback ẩn hoặc cần clean thủ công không nhận receipt verified. Worker kiểm lại mapping/source, đối chiếu sidecar, rồi publish không thay thế file đã có. Receipt nằm trong sidecar schema 1 và khóa digest của artifact. Checkpoint chapter dùng helper JSON atomic của backend. Resume đọc receipt và kiểm lại source, mapping, render và bytes file. Output cũ, thiếu sidecar, hoặc sửa tay chưa reconcile được giữ để xử lý tiếp. Trạng thái verified là kiểm kỹ thuật output draft.

Synthetic fault kiểm save thiếu, clash sau publication một phần, mất checkpoint sau receipt, sidecar thiếu/sai revision, source và bản dịch đổi, blank/exclusion, legacy và idempotent resume. Lỗi lịch sử `Save a Copy disk error (-1)` của Vol 34 vẫn chưa xác định nguyên nhân. [Regression Python](../../tests/test_release_output_integrity.py) · [Regression JSX](../../tests/test_release_output_integrity.js)

### Stage-boundary preflight Vol 27 đã đạt

Đã kiểm checksum 187 ảnh nguồn và 187 snapshot lịch sử, xác minh manifest schema, ordinal, source/profile/mapping revision. Đủ 967/967 vùng cần dàn. Có 21 trang pass-through gồm 19 trang không có segment và 2 trang chỉ có vùng excluded. 25 vùng excluded toàn tập có lý do lưu là `outside_bubble`. Không suy ảnh là trắng hay bìa chỉ từ số vùng. Dữ liệu Vol 34 có 173 trang đủ mapping hiện tại, gồm cả 104–105 và 115. Tám trang 170–177 thiếu 51 vùng nên không thể tái xuất đủ nội dung từ dữ liệu đã lưu. Con số 173 mô tả đầu vào tái xuất. 10 PDF thiếu chữ và một trang không có PDF mô tả output lịch sử.

Bản sao Vol 27 dùng OCR, detection geometry, draft/semantic và lịch sử checkpoint từ archive. Photoshop chạy snapshot verify, clean `art_draft`, typeset P4-A, export, mở lại và ghi checkpoint thật. Worker chỉ chấp nhận các operation local của phép thử, kết nối giới hạn ở loopback, backend CPU. Phép chạy đo từ stage boundary. Preflight JSON (`work/rh3_vol27_native/preflight.json`) · Script preflight (`work/rh3_vol27_native/preflight.py`)

### Lặp lại lượt native từ stage boundary

Kiểm Photoshop 26.11.7 không có tài liệu đang mở. Chạy preflight từ root repo với Python 3.12 của dự án. Chuẩn bị bản sao model cache chỉ đọc ở runtime test, mask nguồn trong cây scan cô lập và launcher bridge có allowlist operation. Generator dùng lại các hàm JSX build, clean, layout, save và verify. Runner chỉ điều phối từng trang, sample telemetry và ghi kết quả. Có thể giới hạn smoke bằng `limit.txt`, tiếp tục qua số trang đã ghi trong `results.json` hoặc dừng an toàn qua marker `cancel` trong sandbox. Kết quả đổi stage hoặc preset cần sandbox và manifest mới.

Runner native (`work/rh3_vol27_native/run_native.py`) · Generator JSX (`work/rh3_vol27_native/generate_harness.py`) · Bộ tổng hợp telemetry và đối chiếu output (`work/rh3_vol27_native/verify_evidence.py`) · Python regression log (`work/rh3_vol27_native/python-regression.log`) · JS regression log (`work/rh3_vol27_native/js-regression.log`)

### Lỗi save native quan sát được

Vol 27 trang `086.jpeg` tái lập thông báo Save a Copy `disk error (-1)` trên Photoshop 26.11.7. P1 ghi lần đầu và lần retry lần lượt khoảng 1,247 s và 1,195 s, cả hai trả `-1`. Không có `086.pdf` hay sidecar trong output và checkpoint giữ trạng thái failed. Dung lượng filesystem đo gần thời điểm đó khoảng 104 GiB trống. Log chưa xác định được lớp, điều kiện lưu hoặc tình trạng thư mục tạm gây lỗi. Đây là bằng chứng native về guard khi gặp lỗi cùng mã ở Vol 27. Nguyên nhân lịch sử của `115.jpg` Vol 34 vẫn mở. Trace P1 (`work/rh3_vol27_native/p1.jsonl`) · Kết quả từng trang (`work/rh3_vol27_native/results.json`)

### Kết quả Stage-boundary Replay Vol 27 · hoàn tất 187 lượt xử lý

Bản chạy có smoke, một lần tạm dừng để chỉnh thứ tự gắn tên layer xác minh, rồi tiếp tục từ checkpoint. Lượt tiếp tục kết thúc mã 0 ở trang cuối. Đối soát độc lập sau khi chạy dùng lại receipt, SHA-256 PDF, digest sidecar và revision ghép từ nguồn/mapping/render. Kiểm thêm bằng RPC resume, hai output mẫu được công nhận lại qua receipt và 086 được trả về ready khi chưa có artifact.

| Kết quả | Quan sát |
|---|---|
| Ordinal và checkpoint | 187/187 trang đi qua runner. Checkpoint cuối đủ 187 mục theo đúng thứ tự của preflight. |
| Output đã xác minh | **110 PDF và 110 sidecar**, gồm **440/967 vùng** đã được đặt và xác minh layer chữ editable, cùng toàn bộ 21 trang pass-through không yêu cầu đặt chữ. 110 receipt khớp digest độc lập. |
| Giữ ở trạng thái cần xử lý | **77 trang**. 76 trang còn ít nhất một vùng cần clean thủ công hoặc layout không đủ điều kiện. Trang `086.jpeg` có lỗi Save a Copy cả hai lần. Không tìm thấy PDF ở đầu ra chuẩn cho các trang pending. |
| Trùng hoặc mồ côi | 0 PDF ngoài danh mục được xác minh. 0 thư mục staging export và snapshot tạm còn lại. 3 thư mục RPC của các lần khởi động/thử bị hủy vẫn nằm riêng trong runtime test để chẩn đoán. |
| Phạm vi native | Xác minh snapshot, clean CPU, typeset P4-A, Photoshop PDF save/reopen, kiểm layer và checkpoint. Detection, OCR và nội dung dịch đến từ archive. Hai test regression riêng kiểm resume/stale và lỗi synthetic. |

Mục tiêu độ toàn vẹn của gate đạt trên dữ liệu đã thử. Vol 27 còn 77 trang pending để đạt output hoàn chỉnh toàn tập. Với 76 trang cần clean/layout, báo cáo chỉ xác nhận guard đã giữ lại trang. Chưa phân loại từng vùng theo nguyên nhân và chưa thay đổi engine hoặc thuật toán P4-A.

| Telemetry | Giá trị |
|---|---|
| Wall time | 3.312,898 s (**55 phút 13 giây**) gồm smoke, đoạn tạm dừng và lượt tiếp tục. Lượt tiếp tục 3.259,609 s. Tổng thời gian từng trang đã ghi 3.207,519 s. Phần bootstrap AppleScript riêng trước khi xử lý trang nằm trong log. |
| Stage P1 p50 / p95 | Snapshot **0,804 / 0,895 s** (`n=188`). RPC clean **2,550 / 18,338 s** (`n=188`). Tạo layer chữ **5,845 / 14,575 s** (`n=187`). Save lần đầu **1,526 / 2,524 s** (`n=111`). Reopen **0,234 / 0,515 s** (`n=105`, span riêng thêm sau smoke). Checkpoint RPC **0,266 / 0,368 s** (`n=185` span đã flush, file checkpoint xác nhận đủ 187 mục). |
| Đỉnh RSS lấy mẫu | Photoshop **2.033 MiB**. Worker **2.867 MiB**. |
| Memory pressure và swap | `memory_pressure` ghi free-percent thấp nhất **32%**. Swap host **3.022 → 13.474 MiB**, đỉnh **16.061 MiB**. Trung vị RSS Photoshop theo bốn cửa sổ của lượt tiếp tục là **1.040/992/1.046/1.096 MiB**, worker **1.003/938/921/810 MiB**. Có tăng swap toàn máy trong khi RSS không tăng đều qua các cửa sổ. Mẫu hiện có chưa quy được swap cho bộ nhớ riêng từng tiến trình hoặc cho một model. |
| Model lifecycle | High-water cache quan sát được của LaMa, CTD và head đều là **1 miss, 1 entry** mỗi model. P1 chưa ghi bộ đếm unload hoàn chỉnh cho cả ba runtime. |
| Đĩa | 110 PDF chiếm **1.382.522.932 byte**. Dung lượng đĩa trống ghi từ khoảng **112,23 GB** trước lượt đầu đến **110,75 GB** vào cuối phép thử, gồm hoạt động filesystem toàn máy trong khoảng đo. |

Bảng telemetry và trạng thái (`work/rh3_vol27_native/verification-summary.json`) · SHA-256 của 110 PDF (`work/rh3_vol27_native/verified-artifacts.json`) · Native timeline (`work/rh3_vol27_native/native-stdout.log`) · Memory samples (`work/rh3_vol27_native/system.jsonl`)

**Hồi quy cuối tại workspace.** 613 test Python, 35 suite JavaScript và `chapter_dialog.js` đạt. Lượt native chạy harness riêng với phần build/save/verify đã đóng băng cho lượt thử. Kiểm tra tương thích legacy/preview và bảo toàn output khi reconcile chạy trên cây code cuối qua regression. Gate native chưa được xác minh trên Windows. Strict Provider Replay vẫn BLOCKED. Dừng để review trước commit.

## Nghiệm thu riêng Output Integrity Gate

Người dùng nghiệm thu **PASS WITH CONDITIONS** và duyệt commit local độc lập. Commit **`14be67a43c6e43a4a6ef2f785c2a2745d1f1a0f2`**, parent `899a184586922ffe7bbeeee50166e8b5573d8ddc`. Index trước commit chỉ chứa 12 file implementation, allowlist source và regression. Rollback riêng bằng `git revert 14be67a43c6e43a4a6ef2f785c2a2745d1f1a0f2`. Các sửa local có trước nằm ngoài commit. RH3 toàn phần chưa nghiệm thu. Tầng Strict Provider Replay vẫn BLOCKED. Các báo cáo tiếp theo chỉ dùng audit, profiling và reproduction sandbox.

### Kết quả audit sau commit Gate

- Toàn bộ **76/76** trang clean/layout tái lập điểm giữ lại trên 521 vùng được kiểm. Có 100 vùng mang một hoặc nhiều nguyên nhân cụ thể. Ba nhóm lớn nhất là ink clipping (**33 trang, 38 vùng**), route review_only (**26 trang, 31 vùng**) và min-size (**21 trang, 23 vùng**). 21 trang pass-through nằm trong 110 PDF verified. [Audit theo trang, vùng và Pareto](RH3_MANUAL_INTERVENTION_AUDIT.md)
- 086 Vol 27 tái lập `-1` qua hai độ dài đường dẫn. Đối chứng sandbox bỏ riêng hai viền trắng art-inpaint ở B002/B003 lưu và mở lại được PDF có đủ sáu layer chữ editable. Đây là phạm vi nghi vấn cho sửa lỗi nhỏ sau review. Vol 34 trang 115 vẫn thiếu bằng chứng cùng nguyên nhân. [Báo cáo native export](RH3_NATIVE_EXPORT_FAILURE_REPORT.md)
- Hai cửa sổ memory warm và lượt chẩn đoán riêng ghi được footprint, nén, swap-in/out, scratch, RSS và lifecycle cache quan sát được. Dữ liệu chưa tách được nguyên nhân swap theo thành phần và chưa chứng minh memory leak. [Báo cáo profiling](RH3_MEMORY_PROFILING_REPORT.md)

Ưu tiên kế tiếp theo roadmap là P5 cho ink clipping và route clean, với preflight layout dùng kỹ thuật sẵn có và bằng chứng P4-B. P9 tiếp tục chờ bằng chứng về crop/infer. Không thay đổi scope hoàn thành RH3, Strict Provider Replay BLOCKED và Vol 27 vẫn ở mốc 110/187 PDF verified. Chờ review trước thay đổi production tiếp theo.

## P5 và Native Export 086 · kế hoạch chờ review

Gate tại `14be67a43c6e43a4a6ef2f785c2a2745d1f1a0f2` và ba báo cáo audit đã được nghiệm thu. Chưa nghiệm thu RH3 toàn phần. Hai phạm vi dưới đây tách riêng để review, kiểm thử và rollback.

- **P5.** Probe offline CPU tái lập `geometry_clipped`, `ink_clipped_ids` và alpha hậu guard ở 38/38 vùng. Neo mất pixel tối vào seed và phép cắt theo `safe`/miền hàng. 24 vùng có toàn bộ phần bị mất nằm trong hàng chưa trim, 6 có một phần và 8 nằm ngoài. Mẫu ảnh development cho thấy guard vừa trả lại phần glyph ở một số ca, vừa bảo vệ nét tranh ở ca khác. Hai tập đã khóa trước khi có biến thể, development 21 trang/24 vùng, validation 12 trang/14 vùng. Trong đó lần lượt 17 và 11 trang chỉ bị chặn bởi ink clipping. [P5 Test Plan](../plans/P5_INK_CLIPPING_ADAPTIVE_MASK_TEST_PLAN.md) · Đối chiếu từng vùng (`work/p5_gate_preflight_14be67a/baseline-per-region.csv`)
- **Native export 086.** Đã lần theo helper Action Manager của viền art inpaint và hai entry point build/relayout. Kế hoạch kiểm từng layer gây lỗi, descriptor/target, trạng thái document, hiệu ứng trước/sau reopen và thử cùng đường effect trên fixture khác. Tiêu chí giữ viền trắng, PDF editable và sáu layer. Chưa có kết quả chạy native mới hay kết luận chung với 115 Vol 34. [Native Export 086 Test Plan](../plans/RH3_NATIVE_EXPORT_086_BUGFIX_TEST_PLAN.md)

Trạng thái giữ ở **110/187 PDF verified** và Strict Provider Replay **BLOCKED**. Kết quả mới là baseline từ dữ liệu lưu. Targeted tests, full regression, native benchmark và lượt full-volume validation thuộc các mốc sau khi review phạm vi và freeze thuật toán. Telemetry tiếp tục qua P1 và các cửa sổ warm, với lifecycle hiện hành, P7 mặc định false và concurrency giữ nguyên.

## P5 và Native Export 086 · bản sửa độc lập chờ review

P5 đã freeze trước validation. Probe chỉ ra 2/24 vùng development được phục hồi và 0/14 ở validation. Native A/B chạy đủ 12/12 trang validation, giữ pending và overlay đồng nhất trên toàn trang. Hai trang 060 và 182 chuyển từ pending sang verified trong native A/B trên baseline 14be67a. Sáu negative control vẫn verified. Output Integrity Gate chạy nguyên revision và receipt contract, còn artifact của phép thử nằm trong sandbox. [P5 Implementation Report](P5_IMPLEMENTATION_REPORT.md)

Với 086, stroke trực tiếp 4 px trên B003 là điều kiện đủ để tái lập lỗi trong fixture này. Áp viền vào nhóm Normal trên đường PDF editable grayscale đã qua **3/3** lượt native save/reopen/publish. Sáu text layer, các receipt và pixel so với canvas direct 4 px đều đạt. Ba trang đối chứng cùng effect cũng khớp PDF baseline sau reopen. Vẫn thiếu bằng chứng để gắn cùng nguyên nhân cho 115.jpg Vol 34. Hồi quy cuối đạt 615 test Python và 36 script JS. [Native Export 086 Implementation Report](RH3_NATIVE_EXPORT_086_IMPLEMENTATION_REPORT.md)

Hai bản sửa cần review riêng trước commit. Chưa chạy lại toàn Vol 27. Mốc lịch sử **110/187 PDF verified** áp dụng cho lượt toàn volume ban đầu. Strict Provider Replay vẫn **BLOCKED**.

## Review mã nguồn trước khi commit P5 và 086

P5 ở trạng thái **experimental, tắt mặc định**. Chỉ request clean `art_draft` có `experimental_p5: true` mới bật thử nghiệm cho lượt đó. Trên 38 vùng đã khóa, guard mặc định khớp baseline, guard bật khớp candidate đã freeze. Hai trang development phục hồi, validation 0/12, trang 182 chờ editor. Patch mới đã qua 617 test Python, 36 script JS và thử rollback từng gói khi gói kia còn hiện diện. [Diff, bằng chứng bật/tắt và rollback P5](P5_IMPLEMENTATION_REPORT.md)

086 là ứng viên nghiệm thu kỹ thuật trên fixture và đối chứng đã thử. Reopen 086 thành công 3/3 với sáu layer chữ editable và viền trắng 4 px. Với nhóm viền có sẵn, helper nhận diện theo tên và chưa xác minh lại effect đã bị người dùng xóa. Nguyên nhân lịch sử của 115.jpg Vol 34 còn mở. Dừng trước commit. RH3 toàn phần chưa nghiệm thu, Vol 27 giữ mốc 110/187, Strict Provider Replay **BLOCKED**. [Diff, điều kiện và rollback 086](RH3_NATIVE_EXPORT_086_IMPLEMENTATION_REPORT.md)


## Overnight V5/V6 · Recovery regression

Gói local `57c1e874e5cd69864b27726cde4fcfb85d37fd80` xác minh một process fixture tự thoát trong SQLite write và file mở lại với revision/evidence trước transaction. Đã chạy 51 test liên quan worker, checkpoint, autopilot và output integrity. Vol 27 vẫn giữ kết quả lịch sử 110/187 verified. Strict Provider Replay, fault native và lượt toàn volume còn mở. Báo cáo overnight (cục bộ)

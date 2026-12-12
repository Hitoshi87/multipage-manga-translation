# P5 · Ink Clipping & Adaptive Mask Refinement

**Experimental, tắt mặc định, chờ review mã nguồn.** Baseline 14be67a43c6e43a4a6ef2f785c2a2745d1f1a0f2. Benchmark P5 dùng bản sao Vol 27, mapping đã lưu và một worker ONNX Runtime CPU. JSX export giữ đúng baseline để đo riêng P5. [Test plan đã duyệt](../plans/P5_INK_CLIPPING_ADAPTIVE_MASK_TEST_PLAN.md)

## Cách bật và tắt P5

Diff đầu tiên gọi adaptive refinement ngay khi vùng đạt điều kiện. Bản đưa ra review đã sửa điểm này. Trong request `run_engine` cho `art_draft` với `preview=false`, chỉ JSON boolean `"experimental_p5": true` bật P5 cho **một lần clean**. Bỏ trường hoặc gửi `false` để dùng guard baseline. Giá trị sai kiểu, hoặc yêu cầu bật trên engine khác hay preview, bị từ chối trước render. Kết quả opt-in có `experimental_p5: true`. Các request từ Photoshop hiện tại bỏ trường này. Cờ không được lưu vào project, preference hay daemon. Dùng manifest và đích riêng cho arm thử nghiệm vì engine ghi overlay vào thư mục manifest. [Điểm vào RPC](../../manga_ai/cli.py) · [Kiểm tra trong engine](../../manga_ai/engines/__init__.py)

Khi probe P5 gặp lỗi, guard vẫn cắt pixel và giữ region trong review theo baseline. Kết quả ghi loại lỗi theo ID trong `p5_refinement_errors`. Regression đã ép lỗi ở hai vị trí, detector bảo vệ mặt và component proof. Với request mặc định, P5 không chạy probe và không yêu cầu thêm detector. Flat-ink recovery có từ trước vẫn chạy theo điều kiện của nó. [Test qua request thật với fixture tổng hợp](../../tests/test_flat_ink.py)

## Nguyên nhân và giải pháp

Guard cho opaque balloon lấy miền từ hàng dùng để đo chữ, sau đó trim theo box safe. So với miền hàng chưa trim, phép trim giải thích toàn bộ pixel tối bị cắt ở 24 vùng, một phần ở 6, và các pixel còn lại ở 8 vùng nằm ngoài cả miền chưa trim. Probe tái lập đúng alpha hậu guard ở cả 38 vùng. Ảnh nguồn có cả glyph và nét tranh đi vào seed. Kết quả từng ID trước P5 (`work/p5_gate_preflight_14be67a/baseline-per-region.csv`)

Bản sửa dùng seed scan đã xác minh, connected component nguyên vẹn và pixel đã được clean ở bên trong guard để chứng minh glyph đi qua đường cắt. Miền có thể sửa là giao giữa contour detector và miền sáng khép kín đo từ ảnh gốc. Giữ vùng mặt và margin viền. Mỗi component cần vừa giới hạn hình học, đủ tỷ lệ neo với seed, có giấy sáng ổn định quanh glyph và fringe đủ ngắn để loại đường tối hoặc screentone đi kèm. Khoảng kiểm quanh component thay đổi theo bề dày nét đo bằng distance transform. Dilation chỉ tạo miền lấy mẫu giấy. Alpha bổ sung chỉ tô component đủ bằng chứng. Model-supported seed dùng ngưỡng neo riêng vì đã được baseline xác minh lại bằng text box và mặt nạ.

Giữ guard cũ, flat-ink fallback, review_only, shape dàn chữ P4-A, 1107 experimental contract, art-inpaint/tone route và Output Integrity Gate. Nếu bất kỳ nét mục tiêu nào không có proof hoặc ảnh composite còn residual tối trong miền guard, vùng tiếp tục review. [Tích hợp guard](../../manga_ai/clean_layers.py) · [Component proof](../../manga_ai/flat_ink.py) · [Regression geometry và an toàn](../../tests/test_flat_ink.py)

## Kết quả trên tập đã khóa

| Tập | Trang | Vùng clip trước → sau | Phục hồi qua probe guard |
|---|---:|---:|---|
| Development | 21, gồm 17 clip-only | 24 → 22 | 060/B009 và 182/B004 |
| Validation | 12, gồm 11 clip-only | 14 → 14 | 0 vùng. Alpha candidate khớp baseline cho cả 14 vùng. |

Hai file runtime được ghi SHA-256 vào manifest freeze trước khi bắt đầu validation. Không điều chỉnh tham số sau validation. Probe so với mã 14be67a, cùng snapshot, mask, paper finish và backend. Manifest freeze (`work/p5_implementation_14be67a/freeze.json`) · Development (`work/p5_implementation_14be67a/development/metrics.json`) · Validation (`work/p5_implementation_14be67a/validation/metrics.json`)

| Vùng | Pixel RGB đổi | Pixel tối trong seed được phủ, baseline → P5 | Tổng pixel tối trong seed | Pixel đổi ngoài miền hàng chưa trim |
|---|---:|---:|---:|---:|
| 060/B009 | 833 | 30.363 → 31.129 | 31.129 | 0 |
| 182/B004 | 664 | 10.289 → 10.887 | 10.887 | 0 |

Coverage tính trên seed scan và ảnh gốc ở ngưỡng xám <210. Hai trường hợp lần lượt lấy lại 766 và 598 pixel tối. Đối chiếu coverage từ overlay native (`work/p5_implementation_14be67a/ink-coverage.json`)

Đối chiếu ảnh cho thấy hai phần nét từng bị clip là glyph. Không quan sát thấy mất nét tranh, viền hay screentone trong hai crop đổi. Vệt sáng mờ còn thấy ở mức phóng đại, nhất là 182, dù phần glyph tối mục tiêu đã được phủ. Bộ đếm pixel tối chưa tô trong miền hàng chưa trim giảm 766 → 0 ở 060 và 1.262 → 664 ở 182. Bộ đếm này gồm mọi pixel tối trong miền, nên 664 pixel còn lại chưa được phân loại là glyph hay nét khác. Chưa có editor xác nhận chất lượng hai crop. Ảnh nguồn, baseline, candidate và overlay thay đổi (`work/p5_implementation_14be67a/development-candidate-pairs.png`)

## Native Photoshop và negative control

Hai cửa sổ A/B, mỗi cửa sổ 10 trang, chạy trên Photoshop 26.11.7 từ stage boundary. P5 và baseline dùng cùng mã JSX ở 14be67a. Production Gate xác minh PDF/sidecar, revision và native editable text. **060 và 182 chuyển từ pending sang verified**, lần lượt giữ 10 và 5 vùng chữ trong sidecar. Đọc lại hai receipt bằng đường resume trả `verified`. 034 và 165 là hai ca native validation đại diện, giữ pending. Không quan sát chuyển `review_only` thành auto. Lượt này chỉ xác minh subset, giữ mốc lịch sử toàn Vol 27 ở 110/187.

Sáu negative control 002, 008, 023, 048, 111 và 159 đã export thành công ở baseline và vẫn verified với P5. Overlay trên toàn trang có **0 pixel khác** ở cả sáu. Tập gồm pass-through, bóng thoại nền trắng, nét sát viền, chữ cạnh artwork và art inpaint. Mẫu 048 có screentone cạnh viền trong crop. Các đối chứng có screentone trên ảnh nhưng không kích hoạt tone-restore route. Ở hai trang thay đổi, chỉ 833 và 664 pixel khác trên overlay. Đối chiếu độc lập với contour sáng, outline và vùng mặt cho **0 pixel thay đổi ngoài miền được phép**. Chưa có nhãn false-positive clean do editor xác nhận. Negative control lock (`work/p5_implementation_14be67a/negative-control-lock.json`) · Ảnh đối chứng (`work/p5_implementation_14be67a/negative-controls-visual.png`) · Kiểm phạm vi pixel (`work/p5_implementation_14be67a/native-mask-scope.json`)

| Chỉ số | Baseline CPU | P5 CPU |
|---|---:|---:|
| Wall time của 10 trang | 305,173 s | 311,584 s |
| Clean median / p95 nearest-rank | 18,07 / 22,32 s | 18,62 / 22,11 s |
| Photoshop peak RSS | 2.346,8 MiB | 1.781,2 MiB |
| Worker peak RSS | 3.029,3 MiB | 3.042,9 MiB |
| Physical footprint Photoshop trước lượt | 13,1 G | 13,2 G |
| Swap host đầu → mẫu cuối | 5.538,38 → 5.266,25 MiB | 5.266,25 → 5.090,19 MiB |
| Memory free thấp nhất | 42% | 42% |

Hai cửa sổ warm chạy kế tiếp trong cùng phiên Photoshop. Candidate xuất thêm hai PDF nên wall time chứa thêm save/reopen. Cửa sổ 10 trang chỉ có footprint đầu lượt, và swap là số toàn máy. Số đo mô tả điều kiện lần chạy, chưa đủ quy chênh lệch RSS hoặc swap cho riêng P5. P7 tắt, một worker, no paid API. Native A/B và telemetry (`work/p5_implementation_14be67a/native-summary.json`)

**Validation native đủ 12/12 trang.** Ngoài 034 và 165 đã nằm trong cửa sổ trên, chạy lần lượt hai bản trên 10 trang còn lại với cùng backend CPU. Cả 12 trang đều giữ pending vì required region còn cần xử lý. A/B khớp overlay trên toàn trang, với 0 pixel đổi trên 12/12 trang. Ở cửa sổ bổ sung, thời gian toàn lượt là 229,13 s → 274,67 s, clean median 7,02 s → 7,32 s. Photoshop peak RSS 2.466,5 → 1.487,7 MiB, worker 2.622,6 → 2.641,3 MiB. Swap host ở arm baseline 5.151,31 → 5.357,81 MiB, ở candidate 5.341,81 → 6.141,50 MiB. Hai arm tuần tự, mỗi arm đo một lượt. Chưa đủ mẫu để tách nguyên nhân chênh lệch wall time hoặc swap khỏi điều kiện toàn máy. A/B native theo từng trang validation (`work/p5_implementation_14be67a/validation-native-summary.json`)

## Đối chiếu sau khi thêm opt-in

Replay CPU trên 33 trang và 38 vùng đã khóa, so SHA-256 của PNG overlay, hình học trả về và metadata guard. Khi bỏ cờ, cả 33 trang khớp mã `14be67a`. Khi bật cờ, cả 33 khớp bản runtime đã freeze từ trước validation. Đây là phép so sánh tại guard trên các vùng bị clip trong cohort. Thuật toán trong `flat_ink.py` giữ SHA-256 trong manifest freeze. Kết quả theo từng trang và trạng thái cờ (`work/p5_review_14be67a/guard-parity.json`) · Script tái lập (`work/p5_review_14be67a/verify_guard.py`)

Qua entry point `dispatch → run_engine` với engine thật, replay clean CPU trên 060 và đối chứng 008 từ mapping sandbox đã lưu. Cả bốn kết quả có cùng PNG overlay và các trường quyết định clean với arm native tương ứng đã lưu. Phép thử mới kết thúc tại clean. Bằng chứng PDF/receipt, thời gian clean và đánh giá hình ảnh ở trên đến từ các lượt Photoshop đã chạy trước khi thêm cờ. Kết quả clean RPC (`work/p5_review_14be67a/clean-rpc.json`)

## Diff cho review và rollback

Patch hiện tại gồm `manga_ai/cli.py`, `manga_ai/engines/__init__.py`, `manga_ai/clean_layers.py`, `manga_ai/flat_ink.py` và `tests/test_flat_ink.py`. SHA-256 của diff là `523d9d98b4af297f9af514e81e32e481bb5f7aa74c7838c1516fdb995d6e6012`. Patch trong thư mục benchmark ban đầu là bản trước khi thêm cờ. Dùng diff này để review hoặc rollback. Diff P5 experimental hiện tại (`work/p5_review_14be67a/p5-experimental.patch`)

Từ hai bản sao sạch trích từ `14be67a`, đã áp cả hai patch theo hai thứ tự, gỡ bản áp đầu tiên trong khi giữ bản thứ hai, rồi gỡ bản còn lại. SHA-256 của cả mười file khớp trạng thái mong đợi sau mỗi bước. Mỗi trạng thái chỉ có P5 chạy đạt 46 test Python targeted. Mỗi trạng thái chỉ có 086 chạy đạt bốn script JS targeted. Trong workspace có cả hai patch, bộ đầy đủ đạt 617 test Python và 36 script JS. Ma trận apply/rollback (`work/p5_review_14be67a/rollback-matrix.json`) · Python, exit 0 (`work/p5_review_14be67a/python-offline-suite.log`) · JS (`work/p5_review_14be67a/js.log`)

Một lượt `unittest discover` ghi 617 test đạt nhưng ONNX Runtime bị kẹt tại `OneDsTelemetry::Shutdown` khi tiến trình thoát. Đã kết thúc riêng PID test đó sau khi lấy stack. Lượt thử wrapper qua stdin bị ba lỗi khởi tạo multiprocessing trên macOS. Chạy lại bằng file runner với telemetry ORT tắt riêng trong tiến trình test cho 617/617 đạt, exit 0. Log lượt kẹt khi thoát (`work/p5_review_14be67a/python.log`) · Lượt stdin (`work/p5_review_14be67a/python-telemetry-off.log`) · Runner tái lập (`work/p5_review_14be67a/offline_suite.py`)

Rollback trước commit, từ root của repo, sau khi `--check` thành công trên đúng diff đang review.

    git apply -R --check work/p5_review_14be67a/p5-experimental.patch
    git apply -R work/p5_review_14be67a/p5-experimental.patch

Hai trang phục hồi đều ở development. Validation cải thiện 0/12 trang, 36/38 vùng vẫn bị chặn. Trang 182 còn vệt sáng mờ chờ editor đánh giá. Tạm giữ P5 ở trạng thái experimental. Vol 27 giữ mốc full-volume 110/187. Strict Provider Replay vẫn **BLOCKED**.

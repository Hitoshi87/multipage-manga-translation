# RH3 · Profiling bộ nhớ và swap trên Apple Silicon

**Mac mini M4 16 GB · macOS 27.2.1 · Photoshop 26.11.7.** Lượt toàn Vol 27 trước đó mất **55 phút 13 giây**, peak RSS Photoshop **2.033 MiB**, worker **2.867 MiB**. Swap dùng toàn máy tăng **10.452 MiB**, từ 3.022 đến 13.474 MiB. Lần này lấy mẫu trên cửa sổ nhỏ, dùng một worker CPU và các trang từ chính Vol 27 đó. [Báo cáo lượt toàn volume](RH3_IMPLEMENTATION_REPORT.md)

## Phương pháp

- Hai cửa sổ có trang pass-through, 007/010 giữ lại do lỗi vùng và các lần lặp nguyên trạng 086. Giữ cửa sổ riêng khỏi lượt chẩn đoán 76 trang. Dùng Photoshop đang mở sẵn, kiểm 0 document trước khi bắt đầu. Đây là **warm baseline của tiến trình sống qua lượt volume trước**.
- Các ứng dụng quan sát thấy gồm Adobe Photoshop, Microsoft Edge và renderer, Codex, ChatGPT. Giữ các ứng dụng này hoạt động theo trạng thái có sẵn. Baseline đầu ghi memory free **68%**, swap **5.662,81 MiB**. Photoshop RSS **1.925.152 KiB**, footprint ở `vmmap` **14,7 G**, peak lifetime đã là **50,7 G** khi bắt đầu. Trình đọc không đánh đồng footprint/peak lifetime với RSS hoặc RAM vật lý trực tiếp.
- Thu `ps` theo PID, `vm_stat`, `vm.swapusage`, `memory_pressure`, `df` và cửa sổ `vmmap -summary`/ `lsof`. `vm_stat` dùng trang **16.384 byte**. `progress.json` ghi phase và open document count. Helper ghi số history state trong document trước save. Runner theo dõi ngưỡng dừng free-percent dưới 15% hoặc disk free dưới 8 GiB, không tạo tải RAM/disk nhân tạo.
- Harness bỏ các lệnh purge/GC chủ động cho mục tiêu profiling. Không mở rộng concurrency, không đổi P7 hoặc model lifecycle. Worker ONNX Runtime 1.31.1 với policy CPU, chỉ dùng RPC loopback local. Không chạy CoreML trong cửa sổ này. Baseline, ứng dụng, scratch (`work/rh3_diagnostics_14be67a/baseline-history.jsonl`) · Runner (`work/rh3_diagnostics_14be67a/run_native.py`)

## Diễn giải

Các bộ đếm swap-in/out và compressor đo toàn máy. `vmmap` ghi fingerprint của đúng PID Photoshop và peak lifetime, còn `ps` ghi resident set. Lượt volume trước có swap tăng rõ trong khi RSS theo cửa sổ dao động. Baseline warm này đã có footprint cao khi 0 document và các file scratch Photoshop Temp còn mở, nên không thể lấy chênh lệch từ đầu tiến trình hoặc gán mọi swap cho riêng worker. Cần đo footprint và scratch theo bước nếu muốn tách thành phần ảnh/mask, document/history và model. Các lượt dưới đây chưa chứng minh rò rỉ bộ nhớ và chưa có căn cứ đổi lifecycle.

| Chỉ số | Cửa sổ A · 6 lượt | Cửa sổ B · 3 lượt |
|---|---:|---:|
| Wall time theo runner | 143,454 s | 80,317 s |
| Peak Photoshop RSS | 1.969,0 MiB | 1.327,5 MiB |
| Footprint Photoshop lấy mẫu | 14,7–15,8 G | 12,7–15,0 G |
| Peak worker RSS | 2.496,9 MiB | 3.261,1 MiB |
| Free-percent thấp nhất | 47% | 40% |
| Compressor backing cuối / đỉnh | 6.059,75 / 6.129,59 MiB | 4.176,02 / 7.868,36 MiB |
| Swap đầu → cuối | 5.662,81 → 5.558,75 MiB | 5.558,75 → 5.767,56 MiB |
| Swap-ins / swap-outs sau quy đổi trang | 102,58 / 0 MiB | 180,78 / 392,88 MiB |

Cửa sổ A có lỗi quan sát `record` trùng tên ở bước đo trạng thái trước save của hai ca đối chứng. Retain dữ liệu resource và hai lần lỗi 086 đã đi qua save. Cửa sổ B đã sửa harness và ghi được đối chứng pass-through, cả hai lần tái lập 086, kích thước document, layer, history và đặc tính save. Tại các mốc đo, Photoshop có 0 document giữa các trang, 1 document đang đọc và 2 document trước save. History trước save ở 002 là 4 state, ở 086 là 26. Đây là số state của document mẫu. Không có breakdown byte cho history/cache. Số đo theo cửa sổ (`work/rh3_diagnostics_14be67a/memory-metrics.json`) · Quan sát native (`work/rh3_diagnostics_14be67a/observations.json`)

Các lượt ngắn cho thấy swap có thể giảm hoặc tăng trong cùng phiên warm, còn compressor tăng mạnh rồi giảm trong cửa sổ khác. Footprint giảm từ khoảng 15 G xuống 12,7 G ở cửa sổ B. Dữ liệu ủng hộ đánh giá có phân bổ/nén và giải phóng theo stage. Chưa phân rã phần buffer Photoshop, model hoặc hoạt động ứng dụng khác. Thay đổi lifecycle cần phép đối chứng cùng tập nhỏ với phiên Photoshop khởi động sạch và sampling footprint theo từng boundary. Chưa áp dụng thay đổi đó.

P1 quan sát cache LaMa, CTD và head có high-water 1 entry và 1 miss mỗi cache của worker CPU trong các cửa sổ. Có cache hit khi dùng lại model. Trace chưa có bộ đếm unload hoàn chỉnh hoặc sự kiện lifecycle CoreML cho run này. Các file Photoshop Temp được quan sát trên volume hệ thống, tách khỏi output trên volume dữ liệu. Snapshot ở harness được dọn sau từng trang. Các output/thư mục temp có dữ liệu cần đối chiếu được giữ trong sandbox.

Mẫu `lsof` ở case 041 thấy bốn file Photoshop Temp đang mở trên volume hệ thống. Giá trị độ dài logic được báo là 16 GiB, 16 GiB, 16 GiB và khoảng 4,94 GiB. Không đo được block đã cấp phát từ đường dẫn các file này. Độ dài logic không dùng làm số byte đĩa bị tiêu thụ. `vmmap` cùng mốc ghi footprint 16,5 G và peak lifetime 50,7 G. Mẫu scratch chỉ đọc (`work/rh3_diagnostics_14be67a/scratch-midpoint.json`)

## Lượt chẩn đoán 76 trang

Sau hai cửa sổ, lượt chẩn đoán còn lại chạy **1.615,931 s**, bao gồm ca 086 đối chứng hiệu ứng. Không có lượt chạy lại toàn volume. Peak RSS Photoshop **2.575,6 MiB**, worker **2.901,4 MiB**. Free-percent thấp nhất **33%**. Swap dùng **5.767,56 → 9.229,69 MiB**, peak **10.069,69 MiB**. Compressor backing **3.773,19 → 7.865,64 MiB**, peak **8.358,44 MiB**. Swap-ins và swap-outs lần lượt **325.229** và **555.779 trang 16 KiB**. Đây là bộ đếm toàn máy trong khoảng đo.

Mẫu sau chạy ghi Photoshop cùng PID với **0 document**, RSS **2.548.064 KiB**, footprint **12,5 G**, peak lifetime vẫn **50,7 G**. Swap host ở lần đo này đã xuống **6.571,12 MiB**. Không còn thư mục snapshot tạm của harness. Kết quả cho thấy memory và swap thay đổi cả sau khi tài liệu đóng. Hai cửa sổ warm và lượt clean/layout riêng chưa tách được nguyên nhân của chênh lệch swap toàn volume. Giữ quyết định hoãn đổi lifecycle. Mẫu sau chạy (`work/rh3_diagnostics_14be67a/after.json`) · Bộ đếm theo cửa sổ (`work/rh3_diagnostics_14be67a/memory-metrics.json`)

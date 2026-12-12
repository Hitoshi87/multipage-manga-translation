# MMT V5 — Test Plan Benchmark Chất lượng Translation V4 & Nghiệm thu P2 Pilot

- **Ngày lập:** 2026-12-10
- **Baseline Git HEAD:** `main@52ff22c1f33791698fe1bda208de8c99b07209ff` *(sau khi nghiệm thu P4-A `PASS WITH CONDITIONS`; bảo toàn H0, P1, P2-A/B, P2 Pilot, P7, P3, `prompts.py`, `qa.py` và dữ liệu production)*
- **Ngân sách API của kế hoạch này:** **0 USD (Pha 1 hoàn toàn offline trên dữ liệu đã lưu sẵn ở Vol 31–33 & Vol 35)**. Mọi lượt gọi API bổ sung ở Pha 2 (nếu cần) đều phải có phê duyệt ngân sách rõ ràng trước khi chạy.
- **Nguyên tắc kỷ luật:**
  - Tuyệt đối **không giả lập quyết định của biên tập viên**.
  - Tuyệt đối **không dùng tập held-out `tools/eval_pages.json`** để tinh chỉnh prompt, từ điển, trọng số hay kiến trúc.
  - **Chưa triển khai P4-B, P6, Story Memory, RAG hay mở rộng concurrency** cho đến khi kết quả benchmark này và P2 Pilot chứng minh nhu cầu thực tế bằng số liệu.

---

## 1. Mục tiêu & Câu hỏi quyết định kiến trúc

Kế hoạch này so sánh có kiểm soát **3 trạng thái bản dịch** trên cùng nguồn tiếng Nhật và ngữ cảnh trang:
1. **Arm 1 — Bản dịch nháp (`draft_translation`)**: kết quả pass 1 trong `manga_ai/translation/service.py:run_group()` (trước Integrated Review V4).
2. **Arm 2 — Bản dịch sau Integrated Review V4 (`semantic_translation`)**: kết quả sau pass 2 `manga_ai/translation/continuity.py:review(..., integrated=True)` (`review_scope = 'meaning_naturalness_address'`).
3. **Arm 3 — Bản dịch do người biên tập xác nhận (`human_approved`)**: bản dịch đã được biên tập viên thật xác nhận nghĩa theo contract H0 (`service.accept()`, tách biệt hoàn toàn với `approve_lettering()`).

Ba câu hỏi cốt lõi cần trả lời bằng số liệu thực tế:
1. **Hiệu quả ròng của Integrated Review V4:** Với mức tiêu tốn gần **50% tổng token và thời gian chờ API**, Integrated Review V4 sửa đúng bao nhiêu lỗi thật (`Helped`), làm hỏng bao nhiêu câu đã đúng (`Hurt`), bỏ sót nhóm lỗi nào, và tiết kiệm được bao nhiêu phút sửa tay trên 100 bóng?
2. **Phân bố lỗi còn lại sau V4:** Những lỗi mà biên tập viên vẫn phải sửa tay tập trung ở trục nào (**nghĩa**, **người nói/người nghe**, **xưng hô**, **tên riêng/thuật ngữ**, **ngữ cảnh liên trang**, hay **lỗi OCR/lettering**)?
3. **Điều kiện mở khóa kiến trúc V5 tiếp theo:** Số liệu thực tế có chứng minh nhu cầu triển khai **P6 (SQLite Series Memory)**, **Story Memory / RAG**, **Speaker/Addressee**, hay **Selective Review** — hay chỉ cần tận dụng đúng `cast_prompt`, `address_policy` và bộ nhớ `human_approved` từ P2 đã có sẵn trong MMT?

---

## 2. Hiện trạng Source & Số liệu Baseline đã xác minh trên đĩa (0 API call)

### 2.1 Điểm neo mã nguồn Translation V4
- **Nhóm dịch & Pass 1 (Draft):** [service.py](../../manga_ai/translation/service.py#L999) (`run_group`), [grouping.py](../../manga_ai/translation/grouping.py) (`group_size = 20`, `context_segments = 12`).
- **Pass 2 (Integrated Review V4):** [continuity.py](../../manga_ai/translation/continuity.py#L129) (`review(..., integrated=True)`), [continuity.py](../../manga_ai/translation/continuity.py#L115) (`_adjacent_question_replies`).
- **Bộ nhớ & Thuật ngữ liên nhóm hiện hữu:** [continuity.py](../../manga_ai/translation/continuity.py#L26) (`dialogue_memory`, `limit = 18`), [ledger.py](../../manga_ai/translation/ledger.py#L8) (`causal_ledger`, `limit = 24`), [cast.py](../../manga_ai/translation/cast.py) (`analyse`, `render_prompt`), [address_review.py](../../manga_ai/translation/address_review.py) (rà xưng hô toàn vol theo nhóm 40 bóng).
- **Contract duyệt nghĩa vs lettering:** [service.py](../../manga_ai/translation/service.py#L1475) (`accept` → `status = 'human_approved'`) tách biệt tuyệt đối với [service.py](../../manga_ai/translation/service.py#L1504) (`approve_lettering` → `lettering_status`).

### 2.2 Telemetry thực tế đã có sẵn trên đĩa (Vol 31, 32, 33, 35 — đọc read-only, 0 API call)

| Volume | Nhóm / Bóng (`Held-Out`) | `draft_translation` có sẵn | Bóng IR V4 thay đổi (`%`) | Nhóm `dialogue_review` fail (`bóng cảnh báo`) | Input tokens Draft / IR V4 (`% IR`) | Output tokens Draft / IR V4 (`% IR`) | Thời gian API Draft / IR V4 (`% IR`) | Cấu hình Profile (`glossary` / `cast_prompt` / `address_policy`) | `human_approved` hiện có |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|
| **Vol 31** | `88` / `969` (`29` HO) | `969` (100%) | `439` (**45,3%**) | `3/88` (`18` bóng) | `1,79M` / `1,81M` (**50,3%**) | `265K` / `225K` (**46,0%**) | `5.051 s` / `4.572 s` (**47,5%**) | `331` mục / **trống** / đầy đủ | **0** |
| **Vol 32** | `87` / `866` (`25` HO) | `866` (100%) | `418` (**48,3%**) | `2/87` (`19` bóng) | `1,78M` / `1,74M` (**49,5%**) | `246K` / `198K` (**44,6%**) | `4.165 s` / `3.708 s` (**47,1%**) | `331` mục / **trống** / đầy đủ | **0** |
| **Vol 33** | `90` / `904` (`62` HO) | `904` (100%) | `149` (**16,5%**) | `8/90` (`109` bóng) | `1,72M` / `1,60M` (**48,3%**) | `107K` / `94K` (**46,9%**) | `3.807 s` / `4.433 s` (**53,8%**) | `331` mục / **trống** / đầy đủ | **0** |
| **Vol 35** | `10` / `130` (`0` HO) | `130` (100%) | `6` (**4,6%**) | `0/10` (`0` bóng) | `215K` / `228K` (**51,4%**) | `11,0K` / `9,6K` (**46,6%**) | `223 s` / `206 s` (**47,9%**) | `278` mục / **trống** / **trống** | **0** |

### 2.3 Bốn biến nhiễu (Confounders) bắt buộc phải kiểm soát
1. **Khác biệt `profile_revision` / `prompt_revision` giữa Vol 31–33 và Vol 35:** Vol 35 có `address_policy = ''` và `general_prompt = ''` (trong khi Vol 31–33 có đủ hai trường này), đồng thời khác `prompt_revision`. **Không được gộp chung Vol 35 vào cùng mẫu thống kê tỷ lệ chỉnh sửa của Vol 31–33** mà phải báo cáo tách tầng.
2. **Tỷ lệ lỗi kỹ thuật `dialogue_review_failed` ở Vol 33 (`8/90` nhóm, `109` bóng):** Khi pass 2 lỗi kỹ thuật, `semantic_translation` rơi về giống `draft_translation`. Phải tách riêng nhóm `dialogue_review.status == 'completed'` khỏi nhóm `failed` khi tính chất lượng thuật toán, đồng thời tính cả hai nhóm khi đo độ ổn định vận hành và chi phí API thực tế.
3. **Lỗi nguồn OCR vs Lỗi dịch:** Vol 31–33 có `113 / 119 / 55` bóng gắn cờ `ocr_suspect` (trước khi P3 được áp dụng ở giai đoạn sau). Mọi bóng lỗi do OCR sai tiếng Nhật đầu vào **phải gắn nhãn `OCR_root` và báo cáo tách biệt**, không tính thành lỗi năng lực dịch của LLM.
4. **Dữ liệu sửa tay Photoshop lịch sử (`1.032` lượt khớp log / `972` bóng Vol 31–33) chưa phải `human_approved`:** Chỉ được dùng để lấy mẫu phân tầng nơi editor từng can thiệp, **chỉ trở thành Arm 3 chuẩn sau khi editor xác nhận tường minh nghĩa (`accept`)** qua quy trình P2/chấm mù.

---

## 3. Phân tầng Tập dữ liệu & Quy tắc Chống rò rỉ (Zero-Leakage)

| Tầng dữ liệu | Phạm vi & Nguồn | Số bóng | Vai trò | Kỷ luật rò rỉ |
|---|---|---:|---|---|
| **Tầng 0 — P2 Pilot** *(ưu tiên thực hiện trước)* | `work/p2_pilot_25_sandbox/pilot_batch_25.json` (`20` candidate + `5` conflict; Vol 31: 13, Vol 32: 6, Vol 33: 6; `11/25` bóng có `draft != IR V4`) | **25** | Nghiệm thu workflow editor thật, đo phân tách semantic vs lettering, kiểm tra dữ liệu duyệt có thực sự đi vào `dialogue_memory` + prompt payload hay không (`evaluate_pilot.py`). | **0 held-out**. Không suy rộng 25 bóng thành đại diện toàn bộ manga. |
| **Tầng 1 — Dev Stratified Benchmark** *(Pha 1B, 0 API call)* | Lấy mẫu phân tầng từ **non-held-out Vol 31–33** (cùng `profile` đầy đủ, loại hoàn toàn 15 trang `tools/eval_pages.json` và loại 25 bóng P2 Pilot nếu đã dùng kiểm thử):<br>• `40` bóng IR V4 có sửa (`draft != semantic`, `dialogue_review == completed`)<br>• `40` bóng IR V4 không sửa nhưng có lịch sử sửa tay Photoshop (nghi sót lỗi)<br>• `20` bóng ở **ranh giới nhóm/trang** (`pos ∈ {0, 1, 18, 19}` trong nhóm 20 bóng)<br>• `20` bóng có cờ `speaker_unclear` / `ambiguous_reference` / `address_terms_changed` hoặc chứa thuật ngữ/tên riêng | **120** | Phân tích sâu 7 trục chất lượng, so sánh Arm 1 vs Arm 2 vs Arm 3, chẩn đoán nguyên nhân gốc và hiệu chỉnh rubric chấm. | Loại sạch mọi trang trong `tools/eval_pages.json`. Ẩn danh nhãn Arm 1/Arm 2 (blind A/B) khi editor chấm. |
| **Tầng 2 — Held-Out Confirmation** *(đánh giá 1 lần cuối)* | Toàn bộ 15 trang trong `tools/eval_pages.json` (`Vol 31`: 3 trang / 29 bóng; `Vol 32`: 5 trang / 25 bóng; `Vol 33`: 7 trang / 62 bóng; trong đó `32/116` bóng có `draft != IR V4`) | **116** | Kiểm chứng độc lập kết quả 7 trục sau khi đã chốt toàn bộ quy trình và tiêu chí. | **Tuyệt đối không dùng để chỉnh prompt, glossary, bộ nhớ hay thuật toán.** |

---

## 4. Rubric & Phép đo chi tiết cho 7 Trục đánh giá

### Trục 1 — Độ chính xác ngữ nghĩa (Semantic Accuracy)
- **Nguồn đối chiếu:** Ảnh crop bóng thoại gốc + ngữ cảnh trang hiện tại/kế cận + `segment.jp` + Arm 1 (`draft_translation`) + Arm 2 (`semantic_translation`) + Arm 3 (`human_approved`).
- **Thang phân loại lỗi (trên mỗi bóng):**
  - `Critical` *(3 điểm phạt)*: Đảo nghĩa, sai chủ thể hành động, sai sự kiện cốt truyện, bỏ mất mệnh đề chính hoặc tự bịa thông tin không có trong tiếng Nhật.
  - `Major` *(2 điểm phạt)*: Thiếu/thêm ý phụ làm lệch dụng ý thoại, hiểu nhầm thành ngữ/ẩn dụ hoặc sai ngữ khí rõ rệt (mỉa mai thành nghiêm túc, hỏi thành khẳng định).
  - `Minor` *(1 điểm phạt)*: Đúng nghĩa cốt lõi nhưng diễn đạt cứng, dịch sát word-by-word, thiếu tự nhiên kiểu thoại manga.
- **Tách nguồn gốc bắt buộc:** Mỗi lỗi phải gắn tag `OCR_root` (nếu `segment.jp` đã sai so với ảnh Nhật gốc) hoặc `Translation_root`.
- **Chỉ số tổng hợp:**
  - Số lỗi `Critical` / `Major` / `Minor` và tổng điểm phạt trên **100 bóng** (Arm 1 vs Arm 2, tách riêng tổng và phần `Translation_root`).
  - Ma trận tác động của Integrated Review V4 trên các bóng có thay đổi: **`% Helped`** (giảm mức lỗi), **`% Hurt` (Regression)** (làm tăng mức lỗi hoặc phá câu đã đúng), **`% Neutral`** (đổi cách diễn đạt tương đương).

### Trục 2 — Người nói & Người nghe (Speaker & Addressee Attribution)
- **Hiện trạng dữ liệu:** `cast_prompt = ''` trên cả 4 volume; kết quả hiện chưa lưu trường `speaker`/`addressee` có cấu trúc, chỉ có cờ `speaker_unclear` (`10 / 8 / 16` bóng trên Vol 31–33).
- **Cách đo:** Editor gắn nhãn vàng `(true_speaker, true_addressee, visual_needed: yes/no)` dựa trên trang gốc cho mọi bóng thuộc tầng mẫu (đặc biệt câu khuyết chủ ngữ tiếng Nhật và thoại ngoài khung hình).
- **Chỉ số tổng hợp:**
  - **Tỷ lệ lỗi gán sai người nói hoặc người nghe / 100 bóng** (Arm 1 vs Arm 2), phân tách giữa:
    - *Suy được từ ngữ cảnh text* (`visual_needed = no`) vs *bắt buộc cần hình ảnh trang/panel* (`visual_needed = yes`).
  - **Độ nhạy cảnh báo hiện tại:** Tỷ lệ bóng sai speaker/addressee thực tế có được gắn cờ `speaker_unclear` hoặc `ambiguous_reference` (Recall & Precision của cờ cảnh báo hiện hữu).

### Trục 3 — Xưng hô & Quan hệ nhân vật (Vietnamese Address & Relationship Consistency)
- **Cách đo:** Với mỗi bóng có quan hệ hướng `A → B`, kiểm tra cặp đại từ/danh xưng tiếng Việt (ví dụ *tôi/ông/cháu/anh/em/ngài/cậu/thầy/bác…*) so với chuẩn quan hệ nhân vật tại thời điểm đó của truyện (Temporal Knowledge Boundary — không dùng quan hệ của tập sau áp ngược cho tập trước).
- **Chỉ số tổng hợp:**
  - **Tỷ lệ lỗi xưng hô / 100 bóng** (Arm 1 vs Arm 2), chia 3 nhóm con:
    1. *Sai vai vế / tuổi tác / quan hệ xã hội* (`wrong_hierarchy`),
    2. *Nhảy xưng hô bất nhất trong cùng cảnh* (`intra_scene_drift`),
    3. *Mất đối xứng/bất đối xứng đúng chiều `A→B` vs `B→A`* (`directional_mismatch`).
  - **Kiểm toán riêng IR V4 về xưng hô:** Trên tập bóng có `qa_warnings: address_terms_changed` (`71` ở Vol 31, `56` ở Vol 32, `19` ở Vol 33), tỷ lệ sửa đúng (`Helped`) vs sửa lệch (`Hurt`).

### Trục 4 — Tính nhất quán tên riêng & thuật ngữ (Proper Names & Domain Terminology)
- **Cách đo:** Kết hợp kiểm tra tự động (`qa.py:term_matches`) và đối chiếu thủ công theo 2 nhóm:
  1. **Trong Glossary** (`331` mục Vol 31–33 / `278` mục Vol 35): tuân thủ tuyệt đối tên nhân vật cố định (vd. *Shinjuku*, *Ajisawa*), tên địa điểm/tổ chức đã chốt.
  2. **Ngoài Glossary (thuật ngữ theo chương/tập):** tên nhân vật khách mời trong tập, tên món ăn/nguyên liệu/kỹ thuật ẩm thực, tên công ty/tàu/bệnh viện (những đối tượng mà `causal_ledger` ở [ledger.py](../../manga_ai/translation/ledger.py#L8) đang gánh).
- **Chỉ số tổng hợp:**
  - **Tỷ lệ vi phạm Glossary / 100 lượt xuất hiện** (Arm 1 vs Arm 2).
  - **Tỷ lệ trôi tên riêng / thuật ngữ ngoài Glossary xuyên trang trong cùng volume** (số khái niệm có ≥2 cách dịch khác nhau không chủ đích / tổng số khái niệm lặp lại ≥2 lần).
  - Đóng góp thực tế của `causal_ledger` (`56/88` nhóm Vol 31, `5/10` nhóm Vol 35): tỷ lệ thuật ngữ được giữ đúng vs tỷ lệ giữ nhầm bản nháp sai (`unverified_draft` propagation).

### Trục 5 — Giữ ngữ cảnh liên trang & liên nhóm (Cross-Page & Cross-Group Continuity)
- **Cách đo:** Gắn vị trí từng bóng theo cấu trúc dịch nhóm (`group_size = 20`, `context_segments = 12`):
  - **Bóng trong lõi nhóm** (`index 2..17`, cùng trang hoặc liền kề trong cùng nhóm),
  - **Bóng tại ranh giới nhóm** (`index 0..1` đầu nhóm kế tiếp, `index 18..19` cuối nhóm trước),
  - **Bóng nối câu / hỏi–đáp vắt qua ranh giới trang** (`page N → page N+1`).
- **Chỉ số tổng hợp:**
  - Chênh lệch tỷ lệ lỗi (Nghĩa + Xưng hô + Thuật ngữ) giữa **ranh giới nhóm/trang** vs **lõi nhóm** (`boundary_error_rate − interior_error_rate`).
  - Kiểm toán **nhiễm ngữ cảnh từ bản nháp chưa duyệt (`unverified_draft`)**: trong số các lỗi ở nhóm `k`, bao nhiêu ca xuất phát trực tiếp từ câu sai ở nhóm `k-1` được truyền qua `prior_translations` hoặc `dialogue_memory` (`continuity.py:26`).

### Trục 6 — Thời gian sửa tay của Biên tập viên (Real Human Effort — KHÔNG mô phỏng)
- **Nguyên tắc cứng:** **Không ước đoán hay mô phỏng thời gian biên tập viên.** Mọi con số thời gian đều phải đo từ phiên làm việc thật của editor trên mẫu mù.
- **Thiết kế đo chống thiên kiến (Crossover Blind A/B trên 100 bóng hoặc 2 nửa 60+60 của Tầng 1):**
  - Chia đều các trang/nhóm thành 2 nửa cân bằng (chẵn/lẻ): nửa X hiển thị bản dịch **Arm 1 (Draft)**, nửa Y hiển thị bản dịch **Arm 2 (IR V4)** — **ẩn hoàn toàn nhãn nguồn** để editor không biết mình đang sửa bản nháp hay bản đã qua IR V4.
  - Ghi thời gian bấm giờ thực tế (loại trừ mọi khoảng dừng nghỉ `> 300 giây`, báo cáo minh bạch số khoảng nghỉ đã loại).
- **Tách bắt buộc 3 cấu phần thời gian (đơn vị: phút / 100 bóng):**
  1. **`T_semantic_edit`**: Thời gian đọc tiếng Nhật, kiểm tra ngữ cảnh và sửa nội dung bản dịch nghĩa.
  2. **`T_lettering_edit`**: Thời gian chỉnh font, cỡ chữ, ngắt dòng, vị trí bóng trong Photoshop *(tách khỏi chất lượng dịch)*.
  3. **`T_review_overhead`**: Thời gian thao tác công cụ duyệt/lưu feedback (tách được tự động qua P1 trace `pilot_perf_trace.jsonl` ở P2 Pilot).
- **Chỉ số phụ trợ:** Tỷ lệ bóng không cần sửa nghĩa (`Zero-Edit Semantic Rate %`) và khoảng cách chỉnh sửa chuẩn hóa (character-level edit distance / WER giữa Arm 1/Arm 2 và Arm 3).

### Trục 7 — Chi phí API & Hiệu suất biên (API Cost & Marginal ROI)
- **Nguồn đo 0 USD (Pha 1):** Khai thác trực tiếp `attempt['usage']` và `attempt['dialogue_review']['usage']` trên cả 4 volume (`2.869` bóng) — tách sạch:
  - Số request (Draft / IR V4 / Retry / Vision OCR / Address Review nếu chạy),
  - `prompt_tokens`, `completion_tokens`, `cached_tokens`, `reasoning_tokens`, `image_tokens`,
  - `draft_seconds`, `review_seconds`, `latency_ms` (`p50`, `p95`),
  - Tỷ lệ nhóm thất bại (`failed attempts`, `dialogue_review_failed`).
- **Quy đổi chi phí minh bạch:** Vì `input_price_per_million` và `output_price_per_million` trong profile hiện là `None`, báo cáo xuất **đồng thời**:
  1. **Đơn vị bất biến theo token:** `input_tokens / 100 bóng`, `output_tokens / 100 bóng`, và `tokens / volume (~900 bóng)` cho riêng Draft vs IR V4.
  2. **Đơn vị USD tham chiếu:** áp bảng đơn giá thực tế của model/provider đang dùng tại thời điểm chạy (`jet/gemini-4-carbon` hoặc model đối chứng) và ghi rõ ngày/biểu giá.
- **Chỉ số hiệu suất biên (Marginal ROI của Integrated Review V4):**
  - `ΔLỗi Critical+Major tránh được / 100 bóng` trên mỗi `+100K tokens` (hoặc `+1 USD`) và `+1 phút chờ API` tăng thêm của IR V4.
  - `ΔPhút sửa tay tiết kiệm được / 100 bóng` so với chi phí API tăng thêm của IR V4.

---

## 5. Lộ trình thực thi 2 Pha & Quy trình Nghiệm thu P2 Pilot ngay bây giờ

### Pha 1A — Nghiệm thu thủ công P2 Pilot (Ưu tiên số 1, 0 API call, không giả lập)
1. **Giữ nguyên sandbox cô lập:** `work/p2_pilot_25_sandbox/` (25 ứng viên: 20 candidate + 5 conflict, 0 held-out, 0 quyết định giả lập).
2. **Thao tác của biên tập viên thật trong Photoshop (`1107-ui.7`):**
   - Mở hộp thoại *Nhập sửa tay* (P2-B) trỏ vào bản sao sandbox `work/p2_pilot_25_sandbox/`.
   - Bật đồng hồ bấm giờ / (tùy chọn) bật P1 trace `pilot_perf_trace.jsonl` để tách thời gian chủ động vs UI/RPC overhead.
   - Duyệt thật đủ 25 ứng viên với phân tách tuyệt đối: **Chỉ ghi nhận** vs **Duyệt nghĩa (`accept`)** vs **Duyệt lettering (`approve_lettering`)** vs **Bỏ qua**; kiểm tra các conflict không thể ghi đè mơ hồ.
3. **Đánh giá tự động read-only sau khi bạn duyệt xong:**
   ```bash
   .venv/bin/python work/p2_pilot_25_sandbox/evaluate_pilot.py
   ```
   Xác minh đủ 5 hạng mục bắt buộc:
   - Phân tách tuyệt đối `human_approved` (semantic) vs `lettering_status`,
   - Xác nhận bản đã duyệt **thực sự xuất hiện trong `dialogue_memory` VÀ trong prompt payload đã lắp ghép** (không chỉ dừng ở "đủ điều kiện"), đồng thời kiểm tra chế độ `enforce_historical_time=True` chống rò rỉ dữ liệu tương lai,
   - Tách riêng thời gian biên tập chủ động vs thời gian phát sinh do thao tác duyệt feedback,
   - Kiểm tra nguy cơ nhiễm ngữ cảnh, nhầm nhân vật, ghi đè `source_revision` và lọt bản sửa lettering sang bản dịch nghĩa,
   - Không diễn giải mẫu 25 ứng viên thành đại diện toàn bộ manga.

### Pha 1B — Blind Quality Audit Translation V4 trên dữ liệu sẵn có (0 API call)
1. Viết script **read-only** xuất gói chấm mù JSON/HTML từ Vol 31–33 (Tầng 1: 120 bóng phi held-out, sau đó Tầng 2: 116 bóng held-out):
   - Mỗi bóng chỉ hiển thị ảnh crop gốc, trang ngữ cảnh, `segment.jp`, và hai phương án ẩn danh `Phiên bản X` / `Phiên bản Y` (tráo ngẫu nhiên Arm 1 vs Arm 2 theo seed cố định, giải mã ở bước tổng hợp).
   - Kèm ô nhập nhãn 7 trục: mức lỗi nghĩa + `OCR_root/Translation_root`, `(speaker, addressee, visual_needed)`, lỗi xưng hô, lỗi tên riêng/thuật ngữ, bản dịch xác nhận cuối cùng (Arm 3) và đồng hồ đo `T_semantic_edit`.
2. Tổng hợp báo cáo `docs/implementation/TRANSLATION_V4_BENCHMARK_REPORT.md` cho đủ 7 trục + ma trận `Helped / Hurt / Neutral` + phân tích chi phí API theo từng volume.

### Pha 2 — Chỉ mở khi có bằng chứng từ Pha 1 và được phê duyệt ngân sách API
- **Không tự động chạy.** Chỉ đề xuất chạy thử có kiểm soát (kèm dự toán USD trước khi chạy) nếu Pha 1 cho thấy một giả thuyết cụ thể cần kiểm chứng trực tiếp bằng API (ví dụ: bật `cast_prompt` có sẵn từ `cast.py`, hoặc thử **Selective Review** chỉ chạy IR V4 trên nhóm có cờ rủi ro thay vì 100% nhóm).

---

## 6. Cổng quyết định dựa trên bằng chứng cho các gói V5 tiếp theo

Không triển khai bất kỳ gói kiến trúc mới nào khi chưa vượt qua cổng số liệu tương ứng từ Pha 1:

| Gói V5 đang chờ | Bằng chứng thực tế bắt buộc từ Benchmark Translation V4 + P2 Pilot | Nếu KHÔNG đạt ngưỡng |
|---|---|---|
| **P6-A/B/C — SQLite Series Memory** *(tên, thuật ngữ, xưng hô có provenance)* | Lỗi **nhất quán tên riêng/thuật ngữ (Trục 4)** hoặc **xưng hô xuyên chương/tập (Trục 3)** chiếm **≥ 25%** tổng lỗi `Critical + Major` sau IR V4 **VÀ** P2 Pilot chứng minh dữ liệu `human_approved` thực sự đi vào prompt và cải thiện đầu ra mà `glossary`/`causal_ledger` hiện tại không giải quyết được. | Chưa cần SQLite mới; ưu tiên hoàn thiện `glossary`, `address_policy` và đồng bộ `human_approved` vào JSON hiện có. |
| **Speaker / Addressee Tracking** *(V5.1+ hoặc bổ trợ P6-B)* | Lỗi **người nói/người nghe (Trục 2)** chiếm **≥ 20%** tổng lỗi `Critical + Major` sau IR V4 **sau khi** đã kiểm tra tác động của `cast_prompt` sẵn có. | Tận dụng `cast.py` + `cast_prompt` hiện có trước; chưa xây bộ gán tự động mới. |
| **Story Memory / Semantic RAG (P8)** | Lỗi **mất ngữ cảnh xa liên chương/liên volume** (vượt quá cửa sổ `context_segments = 12` + `dialogue_memory = 18`) chiếm **≥ 15%** tổng lỗi `Critical + Major` trên tập thực tế. | Tiếp tục **Defer** RAG/Story Memory để tránh tăng RAM, độ phức tạp và rủi ro nhiễu ngữ cảnh. |
| **Adaptive / Selective Integrated Review** | IR V4 tiêu tốn **~48–51% token & ~48% thời gian API** nhưng trên các nhóm sạch/ít cờ có tỷ lệ `Helped < 5%` hoặc `Hurt ≥ Helped`, trong khi vẫn giữ chất lượng trên nhóm nhiều rủi ro. | Giữ nguyên Integrated Review V4 hiện tại làm baseline (đúng yêu cầu R04). |
| **P4-B — Typesetting Performance** | Editor xác nhận bottleneck sản xuất nằm ở tốc độ `text_layer_creation` (`p50 = 8,93 s/trang` từ P1) hơn là thời gian sửa dịch nghĩa (`Trục 6`). | Giữ P4-B ở trạng thái `Benchmark` chờ lượt. |

---

## 7. Sản phẩm bàn giao tiếp theo (khi bạn hoàn tất duyệt P2 Pilot hoặc phê duyệt xuất gói chấm mù Pha 1B)

1. Báo cáo nghiệm thu **P2 Pilot** thật từ `evaluate_pilot.py` (0 quyết định giả lập).
2. Công cụ xuất gói chấm mù offline (0 API call) cho Tầng 1 (120 bóng dev) và Tầng 2 (116 bóng held-out) kèm tổng hợp telemetry API chi tiết Vol 31–35.
3. Báo cáo **Translation V4 Quality Benchmark** đầy đủ 7 trục và khuyến nghị gói V5 tiếp theo dựa hoàn toàn trên bằng chứng đo được.

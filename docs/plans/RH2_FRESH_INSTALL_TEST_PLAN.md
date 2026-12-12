# RH2 · Fresh installation & dependency reproducibility

**Nghiệm thu ngày 10/12/2026 — PASS WITH CONDITIONS.** macOS Apple Silicon fresh dependency installation verified. Hai venv độc lập tái lập 8/8 wheel. Trong venv thứ ba, `setup.py --install --profile auto` hoàn tất với 16/16 artifact Auto từ cache. CPU fallback đã chạy suy luận thật. Cache All đạt 27/28, thiếu AOT tùy chọn. Fresh model download, máy macOS hoàn toàn trắng và Windows native chưa được xác minh. Kết quả gắn với ZIP đã nghiệm thu, trong đó riêng `CONTRIBUTING.md` khác Git tree RH1 do sửa local chưa stage. RH2 chỉ tạo bằng chứng và tài liệu.

**Mục tiêu.** Xác định người dùng macOS arm64 có thể dựng worker profile auto từ ZIP RH1 nào, với Python, wheel, OCR và provider nào. Artifact đầu vào là source.zip có SHA-256 `6e2880cc137f83363521c72948bd1b16103646fd0e1917535c0e6e72fa2738c7`, 319 member. RH1 đã thử thư mục giải nén có copy site-packages. RH2 kiểm riêng ranh giới cài dependency từ PyPI.

## Audit trước phép thử

Setup dùng Python 3.12, tạo venv, nâng pip và cài lần lượt requirements.txt / requirements-auto.txt rồi tải model auto trước khi chạy doctor. Các dải phiên bản cho phép resolver chọn bản mới. Lock hiện có mô tả một cấu hình đã thử. Tesseract là binary ngoài venv. CLI doctor kiểm import trong subprocess, 7 ngôn ngữ, model size/hash và phiên bản Python. Hardware router chọn CPU khi provider yêu cầu vắng. Phần tự phục hồi toàn chương và độ đúng OCR nằm ngoài phép kiểm cài đặt. [Bộ cài](../../setup.py) · [Model registry](../../manga_ai/model_registry.py) · [Hardware router](../../manga_ai/hardware.py)

## Trình tự và tiêu chí

1. Xác minh hash ZIP và từng member với inventory RH1. Giải nén vào đường dẫn mới. Ghi macOS build, arm64, Python 3.12 hệ thống, pip và Tesseract. Tạo venv mới qua interpreter hệ thống, system-site-packages=false, user-site tắt, bỏ PYTHONPATH. Trước khi cài, các module profile auto phải vắng.
2. Dùng official index https://pypi.org/simple, tắt pip cache và cấu hình index cá nhân. Yêu cầu wheel phù hợp arm64/universal2 và cài requirements nền/auto; ghi resolver report (URL wheel, SHA-256, version), pip check và freeze. Kiểm import thật và đường dẫn module trong venv mới. Lỗi DNS/TLS, thiếu wheel hoặc conflict phải ghi đúng bước. Thử lại bằng quyền mạng được duyệt khi sandbox chặn. Không lấy dependency từ môi trường production.
3. Trước khi gắn cache, chạy doctor --profile auto --verify-models. Kỳ vọng mã lỗi và các weight thiếu. Đối chiếu cache đã có bằng SHA-256/size theo manifest, chỉ cho doctor đọc các file hợp lệ qua cây model của bản giải nén. Chạy lại doctor, ghi ready, imports, Tesseract/languages, models, providers. Kiểm riêng inventory all và trạng thái AOT. Phép kiểm doctor chỉ đọc cache. Kiểm thêm entry point bộ cài mặc định trên các bản sao cache độc lập đã khớp hash.
4. Yêu cầu backend CUDA trên máy khi ORT báo không có CUDA, quan sát session CPU thật qua MMT; chạy một ảnh toàn zero tổng hợp để kiểm inference ra tensor hữu hạn. Phân biệt provider được liệt kê và provider thực thi. Kiểm nhánh thiếu CoreML với danh sách capability thử nghiệm nếu CoreML có mặt. Không chạy tài liệu Photoshop.
5. Lưu bằng chứng local dưới work/, gồm hash, pip report, freeze, phân loại diagnostics/trạng thái cache và kết quả fallback. Kết luận riêng fresh install, offline cache, optional profile và kiểm tra Windows còn thiếu. Một lượt cài xác minh cấu hình tại thời điểm chạy; tái lập byte cần wheel hash, interpreter/OS tương thích và thử lại từ môi trường thứ hai.

## Kết quả thực chạy ngày 10/12/2026

| Phép kiểm | Kết quả quan sát |
|---|---|
| Đầu vào | ZIP RH1 khớp SHA ở trên. Đã kiểm đủ 319 tên, kích thước và hash theo inventory. So với Git tree `899a184`, 318 member trùng blob. Riêng `CONTRIBUTING.md` trong ZIP chứa thay đổi tài liệu local có trước, nằm ngoài phạm vi commit được duyệt. RH2 dùng đúng ZIP đã nghiệm thu. [ZIP và inventory](../implementation/RH1_IMPLEMENTATION_REPORT.md) |
| Cài dependency mới từ PyPI | macOS 27.2.1 (26B131), arm64, Python Homebrew 3.12.16, pip ban đầu 26.2.2. Venv đầu tiên chưa có năm module cần import, system/user site tắt. Resolver tải mới 8 wheel từ files.pythonhosted.org qua index PyPI. Import numpy, cv2, PIL, pytesseract, onnxruntime từ venv và pip check đạt. Resolver report (`work/rh2_fresh_899a184/evidence/pip-report.json`) · Freeze (`work/rh2_fresh_899a184/evidence/freeze.txt`) |
| Cài lại bằng hash | Tạo venv thứ hai, tải từ cùng index, tắt cache. Dùng `--require-hashes` cho cả dependency trực tiếp và bắc cầu. Hai report khớp 8/8 cặp phiên bản/SHA-256, pip check và năm import đạt. Phạm vi tái lập là các wheel trên host này. 8 pin đã dùng (`work/rh2_fresh_899a184/evidence/requirements-rh2-hashes.txt`) · Replay report (`work/rh2_fresh_899a184/evidence/pip-replay.json`) |
| First run, thư mục model rỗng | `doctor --profile auto --verify-models` thoát 2, ready=false, báo thiếu đúng 16/16 artifact. Năm import đều OK. Máy đã có Tesseract 5.5.4 và language packs hệ thống. Doctor trước cache (`work/rh2_fresh_899a184/evidence/doctor-before.json`) |
| Discovery và cache có sẵn | Registry kiểm size và SHA-256 của 28 entry bằng cách đọc cache hiện có. 27 hợp lệ, riêng `aot_manga.safetensors` tùy chọn vắng. Với các file hợp lệ được liên kết vào cây thử chỉ dùng để đọc, doctor auto thoát 0, ready=true, 16/16 OK và đủ eng, jpn, jpn_vert, chi_sim, chi_tra, kor, vie. Doctor sau cache (`work/rh2_fresh_899a184/evidence/doctor-after.json`) · Inventory từng file (`work/rh2_fresh_899a184/evidence/model-check.json`) |
| Bộ cài chính thức | Trên bản giải nén riêng chưa có venv, đặt 16 bản sao cache đã kiểm SHA có inode độc lập. Chạy `setup.py --install --profile auto` từ Python hệ thống. Bộ cài tạo venv thứ ba, nâng pip 26.2.2 lên 26.3.1, cài đủ tám dependency, ghi 16 lần verified, doctor ready=true, kết thúc mã 0. Kiểm tra pip check đạt. Không tải lại weight. Log cài đặt local (`work/rh2_fresh_899a184/evidence/setup-install.log`) |
| CPU fallback | ORT 1.32.0 liệt kê CoreML, Azure và CPU. Yêu cầu CUDA khi provider này vắng. Session thực tế chỉ đăng ký CPU. Input tổng hợp toàn zero [1,3,1600,1600] chạy qua balloon, cả hai output [1,37,52500] và [1,32,400,400] hữu hạn. Khi mô phỏng danh sách provider thiếu CoreML, router Darwin arm64 cũng chọn CPU. Chưa đo GPU/ANE, crash giữa inference hoặc chất lượng mask. Bằng chứng session (`work/rh2_fresh_899a184/evidence/cpu-fallback.json`) |

**Phiên bản đã cài:** numpy 2.5.5, opencv-python-headless 4.14.0.94, Pillow 12.3.0, pytesseract 0.3.13, onnxruntime 1.32.0, packaging 26.4, flatbuffers 25.12.19, protobuf 7.37.0. Trong hai lock tham chiếu của dự án, numpy là 2.5.4, ORT 1.31.1, packaging 26.3 và protobuf 7.36.2. Resolver mặc định có thể tiếp tục chọn phiên bản khác theo thời gian. File hash của phép thử chỉ ghi nhận môi trường arm64 này. [Base lock](../../requirements.lock.txt) · [AI lock](../../requirements-ai.lock.txt)

## Cách lặp lại

Dùng một thư mục trống mới cho mỗi lượt, xác minh ZIP và inventory như bước 1. Từ thư mục giải nén, chạy các lệnh dưới với Python 3.12 hệ thống. Tạo thư mục evidence ngang cấp, lưu report bên ngoài source. Dùng file hash từ lượt đầu khi kiểm khả năng tái lập.

```sh
mkdir -p ../evidence
python3.12 -I -m venv .venv
env -i PATH=/opt/homebrew/bin:/usr/bin:/bin PIP_CONFIG_FILE=/dev/null \
  .venv/bin/python -I -m pip --disable-pip-version-check install \
  --index-url https://pypi.org/simple --no-cache-dir --only-binary=:all: \
  --report ../evidence/pip-report.json -r requirements.txt -r requirements-auto.txt
.venv/bin/python -I -m pip check
.venv/bin/python -B manga_typesetter.py doctor --profile auto --verify-models
```

Sau khi ghi kết quả thiếu model, tạo cây file cho profile auto dưới models/ của bản thử. Đối chiếu từng file với manifest. Khi thử riêng doctor có thể dùng symlink để đọc cache; bộ downloader kiểm containment nên với bộ cài đầy đủ phải dùng bản sao hoặc bản clone filesystem có inode riêng nằm trong cây thử. Kiểm doctor lần hai. Để lặp phép cài dependency trong venv mới, chép file 8 pin vào evidence rồi chạy:

```sh
python3.12 -I -m venv ../replay-venv
env -i PATH=/opt/homebrew/bin:/usr/bin:/bin PIP_CONFIG_FILE=/dev/null \
  ../replay-venv/bin/python -I -m pip --disable-pip-version-check install \
  --index-url https://pypi.org/simple --no-cache-dir --only-binary=:all: \
  --require-hashes --report ../evidence/pip-replay.json \
  -r ../evidence/requirements-rh2-hashes.txt
../replay-venv/bin/python -I -m pip check
```

Trên bản giải nén thứ hai chưa có .venv, sau khi đã đặt 16 bản sao đã kiểm SHA dưới models/, chạy entry point chính thức. Môi trường trống chỉ chuyển PATH và các tùy chọn PyPI vào bộ cài.

```sh
env -i PATH=/opt/homebrew/bin:/usr/bin:/bin PYTHONNOUSERSITE=1 \
  PIP_CONFIG_FILE=/dev/null PIP_INDEX_URL=https://pypi.org/simple \
  PIP_ONLY_BINARY=:all: PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
  /opt/homebrew/bin/python3.12 setup.py --install --profile auto
```

Phép thử cô lập Python trên máy Apple Silicon đã có Homebrew, Python và Tesseract. Cài các prerequisite trên máy macOS mới, tải weight từ upstream khi cache rỗng, các profile tùy chọn đầy đủ và Windows native còn thiếu bằng chứng. Trên Windows cần thử riêng Python launcher, wheel, đường dẫn Unicode, quyền ghi cache và Tesseract. Photoshop và P2/Phase 1B nằm ngoài mục tiêu RH2.

# Dự án ASR tiếng Việt

Chuyển file ghi âm tiếng Việt thành văn bản. Thư mục làm việc là `tts`; mục tiêu là ASR/STT.

**Phạm vi hiện tại: bài tập lớn (BTL).** Demo nhận WAV/MP3/MP4 hoặc âm thanh từ tab trình duyệt, hiển thị và tải bản chép lời bằng mô hình pretrained.

Giao diện cho phép tải tệp tối đa 2 GiB và 120 phút, nhập tên riêng hoặc thuật ngữ gợi ý, chỉnh sửa bản chép và tải TXT. Luồng tải tệp cũng lưu JSON chứa văn bản, mốc thời gian theo đoạn và thông tin lần chạy.

CLI đọc WAV/MP3/MP4, chuẩn hóa audio về mono 16 kHz, tạo waveform SVG, gọi Whisper/PhoWhisper và xuất TXT/JSON. Model mặc định là `vinai/PhoWhisper-small`. Transformers chạy trên CUDA nếu có, với CPU là phương án dự phòng khi dùng `--device auto`.

## Cấu trúc dự án

| Thư mục | Tìm gì ở đây |
|---|---|
| `frontend/` | Giao diện HTML cho tải tệp và chia sẻ tab, xem và tải bản chép |
| `backend/asr_engine/` | CLI và lõi Python xử lý âm thanh, gọi model, lưu kết quả |
| `backend/scripts/`, `backend/tests/` | Chuẩn bị dữ liệu và kiểm thử backend |
| `data/` | Các bản ghi đầu vào |
| `models/`, `outputs/` | Checkpoint và kết quả theo từng lần chạy |

Khi sửa luồng nhận dạng, bắt đầu ở [pipeline.py](backend/asr_engine/app/pipeline.py). Cả hai chế độ dùng [template HTML](frontend/live/index.html).

## Biên bản cuộc họp

Từ thư mục gốc, dùng môi trường demo đã cài Zipformer và Silero VAD (hướng dẫn tải mô hình ở phần dưới).

```bash
PYTHONPATH="$PWD/backend" .cache/asr-env/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8502
```

Mở http://127.0.0.1:8502/meetings/, đặt tên cuộc họp và chọn WAV/MP3/MP4 (tối đa 2 GiB, 120 phút). Chọn số người nói nếu muốn ước lượng người nói cho từng đoạn. Sau khi lưu, bạn có thể mở lại biên bản, bấm mốc thời gian để nghe, đánh dấu đầu việc và tra cứu lời thoại trong cuộc họp đang xem.

Đăng nhập bằng tài khoản `meeting`. Mật khẩu lấy từ biến môi trường `MEETING_PASSWORD`; nếu chưa đặt, sau khi mở trang lần đầu hãy xem tệp `storage/.access-key` trên máy chủ. Dùng một tiến trình Uvicorn cho mỗi kho dữ liệu. Mặc định chỉ mở trên localhost; khi triển khai qua mạng hãy dùng HTTPS. Đây là quyền truy cập của một chủ sở hữu cho toàn bộ kho cuộc họp.

Trình duyệt gửi `Prefer: respond-async` khi tải tệp. FFmpeg chuẩn hóa xuống đĩa, worker đọc PCM theo từng phút và ghi checkpoint trước khi cập nhật tiến độ. Có thể đóng trang và quay lại **Cuộc họp** để xem kết quả, tiếp tục tác vụ lỗi hoặc xóa tác vụ. Tệp tải lên phải được gửi hết một lần. Với phiên trực tiếp, máy chủ lưu bản trộn và nhật ký theo cửa sổ 4–6 giây; khi kết nối ngắt, phần đã nhận được vẫn có thể mở lại. Nút **Xóa cuộc họp** xóa cả âm thanh, đoạn nhận dạng, checkpoint và đầu việc trên máy chủ.

SQLite lưu biên bản và trạng thái đầu việc trong `storage/meetings.sqlite3`. Bản chép gốc và âm thanh chuẩn hóa nằm trong `outputs/demo/<run_id>/`. Để chuyển dữ liệu sang máy khác, sao chép cả hai thư mục khi đã dừng ứng dụng. Đây là demo cục bộ cho một người dùng.

- Phân nhóm người nói dựa trên đặc trưng phổ của từng đoạn ASR và số nhóm đã chọn. Mỗi đoạn có tối đa một nhãn ước lượng, kể cả khi có lời chồng lấn.
- Zipformer nhóm BPE theo khoảng trắng thành đơn vị từ/tiếng, rồi tách đoạn theo khoảng nghỉ hoặc dấu kết câu. Mốc bắt đầu lấy từ token sau khi bù khoảng lặng đầu do VAD phát hiện; mốc cuối là ước lượng khi model chỉ trả thời điểm phát token. Trường `timing` là `token` hoặc `window` (dự phòng). Từng đoạn có mã, người nói, tên hiển thị, mốc đầu/cuối, lời gốc, lời chỉnh sửa và cờ đánh dấu.
- Tóm tắt chọn tối đa ba đoạn đại diện. Đầu việc là gợi ý theo cụm từ tiếng Việt và cần người dùng rà lại.
- Tra cứu dùng vector từ vựng TF-IDF, trả về tối đa ba đoạn có từ khóa liên quan kèm mốc phát lại. Các bước này chạy trên máy, không cần khóa API.

API chính gồm `GET /api/meetings`, `GET /api/meetings/{id}`, `POST /api/meetings?title=...&speakers=0` (thân yêu cầu là dữ liệu tệp, header `x-file-extension`), `PATCH /api/meetings/{id}/tasks/{segment}` (JSON `{"done":true}`) và `POST /api/meetings/{id}/chat` (JSON `{"question":"..."}`). Sửa từng đoạn bằng `PATCH /api/meetings/{id}/segments/{segment}`, xóa toàn bộ bằng `DELETE /api/meetings/{id}`. Các tác vụ có `GET /api/jobs`, `GET /api/jobs/{id}`, `POST /api/jobs/{id}/resume` và `GET /api/jobs/{id}/result`. Với POST/PATCH/DELETE, gửi header `Origin` khớp với địa chỉ ứng dụng.

Để chạy bằng Docker, chuẩn bị mô hình trong `models/` như bên dưới, chạy `docker compose up --build` và mở http://127.0.0.1:8501/meetings/. Nếu cổng 8501 đang bận, đổi cổng phía máy chủ trong `docker-compose.yml`.

## Demo trên trình duyệt

Trên Windows, chạy thủ công từ thư mục gốc dự án bằng PowerShell:

```powershell
$env:PYTHONPATH = "$PWD/backend"
.\.venv\Scripts\python.exe -m uvicorn frontend.live_app:app --host 127.0.0.1 --port 8501
```

Mở http://127.0.0.1:8501/ sau khi server khởi động. Nhấn `Ctrl+C` trong terminal để dừng. Backend tìm FFmpeg trong PATH hoặc cạnh Python đang chạy, kể cả khi môi trường `.venv` chưa được kích hoạt.

Từ thư mục dự án, chạy lệnh sau rồi mở http://127.0.0.1:8501 trên cùng máy.

```bash
PYTHONPATH="$PWD/backend" python -m uvicorn frontend.live_app:app --host 127.0.0.1 --port 8501
```

Hai chế độ dùng chung template HTML/CSS trên cổng 8501 và mô hình Zipformer tiếng Việt trên CPU.

- Trong chế độ **Tải tệp**, chọn tệp WAV, MP3 hoặc MP4 rồi bấm **Nhận dạng**. Bạn có thể nhập từ gợi ý, nghe lại, sửa chữ và tải TXT. Bản chép gốc được lưu trong `outputs/demo/`.
- Trong **Thu trực tiếp** (`/live/`), chọn microphone, tab hoặc cả hai, xác nhận đã thông báo và được người tham gia đồng ý rồi bấm **Bắt đầu thu**. Khi chọn tab, bật chia sẻ âm thanh. Máy chủ lưu bản trộn và biên bản, tối đa 120 phút. Muốn lưu từng nguồn riêng, dùng Chrome trên localhost/HTTPS và chọn thư mục trước khi thu. Nút **Dừng** ngắt các nguồn. Xóa cuộc họp sẽ xóa dữ liệu phía máy chủ; tệp đã xuất trong thư mục cá nhân được quản lý trên máy người dùng.

Trên máy mới, cài FFmpeg để đọc MP3/MP4. Cài thư viện và tải mô hình một lần từ thư mục gốc dự án, sau đó chạy Uvicorn bằng Python của môi trường vừa cài.

```bash
python -m pip install -e '.[demo]' huggingface_hub
hf download hynt/ZipFormer-150M-CR-CTC-RNNT-6000h \
  encoder-epoch-11-avg-2.int8.onnx decoder-epoch-11-avg-2.int8.onnx joiner-epoch-11-avg-2.int8.onnx bpe.model \
  --revision 8c3d474d3d74cb247f4b8c7b0f8b48598ac8c1c6 --local-dir models/ZipFormer-150M-CR-CTC-RNNT-6000h
curl -L -o models/ZipFormer-150M-CR-CTC-RNNT-6000h/silero_vad.onnx \
  https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx
```

`silero_vad.onnx` phát hiện tiếng nói. Đoạn chỉ có nhiễu hoặc khoảng lặng được bỏ qua để mô hình không sinh chữ thừa. Trên Windows PowerShell, dùng `curl.exe` thay cho `curl`, viết lệnh trên một dòng và bỏ dấu `\`.

## Chạy ngay trong workspace hiện tại

Từ thư mục gốc của dự án trên máy demo, dùng môi trường đã cài và mẫu MP3 có sẵn:

```bash
source .cache/asr-env/bin/activate
python -m asr_engine doctor
python -m asr_engine inspect data/media_smoke/sample.mp3
python -m asr_engine transcribe data/media_smoke/sample.mp3 \
  --model models/PhoWhisper-small-clean --local-files-only
```

Chép file ghi âm thật vào `data/my_recording.wav`, sau đó chạy:

```bash
python -m asr_engine transcribe data/my_recording.wav --device cpu
```

Lần đầu cần mạng để tải checkpoint từ Hugging Face. Trong workspace này đã chạy nhận dạng WAV tiếng Việt bằng checkpoint cục bộ `models/PhoWhisper-small-clean`.

Nếu checkpoint đã có đầy đủ trong cache:

```bash
python -m asr_engine transcribe data/my_recording.wav --device cpu --local-files-only
```

Có thể truyền thư mục checkpoint Whisper/PhoWhisper có sẵn qua `--model`. Ví dụ, lệnh sau dùng checkpoint cục bộ để chép lời từ video.

```bash
python -m asr_engine transcribe data/my_recording.mp4 \
  --model models/PhoWhisper-small-clean --local-files-only
```

## Cài trên máy mới có kết nối mạng

Cần Python 3.11–3.13 và `uv`. Các lệnh dưới dùng môi trường riêng trong dự án:

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e '.[dev]'
uv pip install torch --index-url https://download.pytorch.org/whl/cpu
uv pip install -e '.[model]'
python -m asr_engine doctor
```

Lệnh PyTorch trên dành cho CPU. Khi triển khai GPU, chọn bản PyTorch/driver tương thích với máy rồi kiểm tra lại `doctor`; số đo trong workspace không đại diện cho máy của bạn. Trên Windows, kích hoạt bằng `.venv\Scripts\Activate.ps1` trong PowerShell.

SciPy đọc và resample WAV. MP3 và MP4 cần `ffmpeg` trong PATH hoặc cạnh Python đang chạy. Trên Ubuntu có thể cài bằng `sudo apt install ffmpeg`. Với MP4, CLI dùng track âm thanh đầu tiên và giữ khoảng trễ đầu track để timestamp khớp với timeline video.

## Kết quả và cấu hình mỗi lần chạy

```text
outputs/<run_id>/
├── normalized.wav       # Tín hiệu mono 16 kHz thực sự đưa vào model
├── waveform.svg         # Mở bằng trình duyệt để xem tín hiệu
├── audio.json           # Thời lượng, kênh, sample rate, SHA-256 nguồn
├── run.json             # prepared / processing / ready / failed
├── transcript.txt       # Chỉ có khi nhận dạng hoàn tất
└── transcript.json      # Text, segments, model/revision, cấu hình, thời gian
```

Mỗi lần chạy tạo một thư mục riêng. Thất bại khi load/nhận dạng model được lưu `failed` và không sinh transcript giả. Với tín hiệu có **toàn bộ mẫu chuẩn hóa bằng 0**, chương trình trả text rỗng, ghi rõ model chưa chạy; đây chưa phải VAD hay khả năng nhận diện mọi loại nhiễu.

Whisper dùng đường sinh long-form, giữ toàn bộ audio thay vì cắt lấy 30 giây đầu. Timestamp theo đoạn là ước lượng từ model, chưa được đánh giá alignment; vì vậy hiện xuất TXT/JSON, chưa xuất SRT.

CLI nhận WAV/MP3/MP4 tối đa 100 MiB và 600 giây audio sau giải mã. Có thể hạ giới hạn bằng `--max-size-mb` và `--max-duration`. Dùng `--model openai/whisper-small` để thử mô hình đối chứng. `--revision` chọn commit/tag, `--threads` giới hạn thread CPU và `--output-dir` chọn thư mục kết quả.

## Kiểm chứng

```bash
PYTHONPATH="$PWD/backend" python -m pytest
```

Các kiểm thử kiểm tra audio hỏng, resample, tín hiệu ở phần cuối file dài, timestamp, lưu lỗi và không ghi đè kết quả. Có kiểm tra feature extractor thật và native generation của Whisper với model tí hon khởi tạo ngẫu nhiên/token ép sẵn để kiểm chứng chạy qua 30 giây; chúng **không chứng minh độ chính xác nhận dạng lời nói** và không tải pretrained model.

## Kiểm tra timestamp

```bash
PYTHONPATH=backend .cache/asr-env/bin/python backend/scripts/evaluate_timestamps.py \
  tests/fixtures/fleurs_vi_boundaries.jsonl \
  --parquet data/fleurs_vi_clean/parquet/validation-00000-of-00001.parquet
```

Ba mốc đầu/cuối lời nói trong fixture do trợ lý đánh dấu trực quan trên phổ âm của ba clip FLEURS validation (ID 1573, 1628, 1578), trước khi chạy dự đoán trên chúng. Đây là mẫu kiểm tra phát triển có dùng khi điều chỉnh VAD. Sai lệch tuyệt đối trung bình đầu/cuối là 0,093/0,120 giây với token + VAD và 1,100/0,687 giây khi dùng biên cửa sổ. Mẫu nhỏ này chưa đo độ chính xác từng từ hoặc cuộc họp nhiều người.

Lặp lại cùng lệnh với `tests/fixtures/fleurs_vi_holdout.jsonl` để kiểm tra ba clip khác (ID 1564, 1654, 1513), được đánh dấu trên phổ âm trước khi chạy phép đo và không dùng khi điều chỉnh VAD. MAE đầu/cuối lời nói là 0,119/0,053 giây, so với 1,030/0,910 giây theo biên cửa sổ. Sáu tiếng đầu/cuối được đánh dấu đều khớp văn bản, MAE đầu/cuối của chúng là 0,076/0,113 giây. Đây là nhãn kiểm tra do trợ lý đọc phổ âm, không phải nhãn từ vựng chính thức của FLEURS.

Có thể thay fixture bằng JSONL gán nhãn độc lập của VIVOS/FLEURS hoặc bản ghi riêng. Mỗi dòng chứa `audio_path`, `start`, `end` tính bằng giây và tùy chọn `words: [{"text":"...", "start":0.5, "end":0.8}]`. Dùng `--audio-dir` cho WAV/MP3/MP4 rời. Công cụ báo số từ khớp, tổng số từ có nhãn và MAE trên các từ khớp theo thứ tự.

## Đánh giá nhận dạng trên FLEURS và VIVOS

Đợt đánh giá ngày 07/12/2026 chạy hai model trên cùng audio và bản chép tham chiếu của **1.617 bản ghi** thuộc toàn bộ tập test tiếng Việt của [FLEURS](https://huggingface.co/datasets/google/fleurs) và tập test của [VIVOS](https://huggingface.co/datasets/AILAB-VNUHCM/vivos). WER tính trên đơn vị tách theo khoảng trắng. CER tính theo ký tự sau khi bỏ khoảng trắng. Hai phép đo giữ dấu tiếng Việt và tính ca lỗi nhận dạng như bản chép rỗng.

| Tập test | Bản ghi | Zipformer WER / CER | PhoWhisper-small WER / CER |
| --- | ---: | ---: | ---: |
| FLEURS tiếng Việt | 857 | 8,15% / 5,88% | 18,42% / 13,77% |
| VIVOS | 760 | 4,25% / 2,40% | 31,75% / 22,38% |

Zipformer chạy trên CPU. PhoWhisper-small chạy trên GPU và dùng cấu hình xuất timestamp của dự án. Một bản ghi FLEURS của PhoWhisper không trả bản chép do timestamp vượt thời lượng audio. Thời gian suy luận được lưu theo từng cấu hình thiết bị.

Trong phép thử bổ sung trên cùng 760 bản ghi VIVOS, PhoWhisper-small đạt **6,20% WER và 3,29% CER** khi tắt đầu ra timestamp. Số lỗi chèn giảm từ 1.919 xuống 15 theo cách chấm trên.

Xem [bảng điểm CSV](output/benchmark/2026-12-07/summary.csv), [kết quả chi tiết JSON](output/benchmark/2026-12-07/summary.json) và [phép thử tắt timestamp](output/benchmark/2026-12-07/vivos-phowhisper-no-timestamps.metrics.json). [Model card Zipformer](https://huggingface.co/hynt/ZipFormer-150M-CR-CTC-RNNT-6000h#training-data) có liệt kê FLEURS trong nguồn huấn luyện. Mức trùng ở cấp bản ghi test chưa được xác minh.

## Công cụ hỗ trợ và báo cáo

- `backend/scripts/audit_local_fleurs.py`: kiểm tra checksum, manifest và các tệp WAV/TXT của dữ liệu FLEURS cục bộ; cần thư viện dữ liệu trong nhóm `[data]`.
- `backend/scripts/prepare_home_assets.py`: chuẩn bị FFmpeg, bản sao checkpoint và mẫu MP3/MP4 từ dữ liệu cục bộ đã có. Cần thêm `imageio-ffmpeg`, thư viện model và dữ liệu/checkpoint tương ứng; script không tự tải toàn bộ tài nguyên.
- `backend/scripts/run_with_doh.py`: chạy một module hoặc script Python với bộ phân giải DNS qua HTTPS trong riêng tiến trình đó. Chỉ dùng khi cần xử lý lỗi DNS; không sửa cấu hình DNS của Windows.
- [Báo cáo đồ án Word ngày 01/12/2026](output/docx/bao_cao_do_an_ASR_2026-12-01.docx).
- [Báo cáo kiểm chứng PDF ngày 30/11/2026](output/pdf/bao_cao_tts_asr_verified_2026-11-30.pdf).

Các báo cáo mô tả trạng thái tại ngày ghi trên tên tệp. Hướng dẫn chạy hiện tại nằm trong README này. Dữ liệu, checkpoint, môi trường Python và kết quả chạy trong `outputs/` được giữ ở máy, không đưa lên Git.

## Việc tiếp theo

Đánh giá thêm trên bản ghi thực tế của người dùng và đo sai lệch mốc thời gian theo đoạn.

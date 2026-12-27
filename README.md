# Dự án ASR tiếng Việt

Chuyển file ghi âm tiếng Việt thành văn bản. Thư mục làm việc là `tts`; mục tiêu là ASR/STT.

**Phạm vi hiện tại: bài tập lớn (BTL).** Demo nhận WAV/MP3/MP4 hoặc âm thanh từ tab trình duyệt, hiển thị và tải bản chép lời bằng mô hình pretrained.

Giao diện cho phép tải tệp tối đa 100 MiB và 5 phút, nhập tên riêng hoặc thuật ngữ gợi ý, chỉnh sửa bản chép và tải TXT. Luồng tải tệp cũng lưu JSON chứa văn bản, mốc thời gian theo đoạn và thông tin lần chạy.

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
- Trong chế độ **Âm thanh từ tab** (`/live/`), mở nội dung có tiếng nói trong tab Chrome khác, bấm **Chia sẻ tab**, chọn tab đó và bật chia sẻ âm thanh. WebSocket gửi tiếng đến backend và bản chép hiện theo từng đoạn. Có thể bật **Lưu bản quay** trước khi chia sẻ để tải hình và tiếng sau khi dừng. Mỗi phiên dài tối đa 5 phút. Mốc tính từ lúc bắt đầu chia sẻ tab.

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

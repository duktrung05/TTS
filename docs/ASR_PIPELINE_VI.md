# Workflow nhận dạng tiếng Việt của dự án

## Tóm tắt để trình bày trong một phút

**Bài toán.** Người dùng có một bản ghi hoặc video tiếng Việt và muốn lấy phần lời nói dưới dạng văn bản. Ví dụ dùng trong demo là một bản đọc FLEURS có lời gốc để đối chiếu. FLEURS cung cấp mẫu kiểm tra, còn Zipformer là mô hình tiếng Việt đã huấn luyện sẵn.

**Luồng xử lý.** Chọn WAV, MP3 hoặc MP4 trên giao diện Streamlit → backend đọc âm thanh và chuẩn hóa → Zipformer nhận dạng tiếng Việt ngay trên máy → giao diện hiện bản chép, thời gian xử lý và nút tải TXT.

| Vấn đề khi xử lý | Kỹ thuật đang dùng | Tác dụng trong demo |
|---|---|---|
| File ghi âm có nhiều định dạng, số kênh và tần số lấy mẫu | SciPy đọc WAV. FFmpeg giải mã MP3 hoặc lấy track âm thanh đầu tiên của MP4. Backend đưa tín hiệu về một kênh, 16.000 mẫu mỗi giây. | Cùng một mô hình xử lý được cả bản ghi và video. |
| Bản ghi dài | Zipformer xử lý các cửa sổ liên tiếp, chọn điểm cắt ở vùng âm lượng thấp và ghép văn bản theo thứ tự. | JSON ghi biên của mỗi cửa sổ có lời. |
| File hỏng, quá dài hoặc im lặng hoàn toàn | Backend kiểm tra dữ liệu khi giải mã. Demo giới hạn 5 phút và 100 MiB. Nếu mọi mẫu âm thanh đều bằng 0, hệ thống trả văn bản rỗng và bỏ qua bước chạy mô hình. | Người dùng nhận thông báo lỗi hoặc kết quả phù hợp với đầu vào. |
| Mô hình có thể nghe nhầm từ | Có thể nhập từ gợi ý trước khi nhận dạng rồi nghe lại và sửa bản chép trên giao diện. | TXT tải về chứa nội dung đã sửa. Bản gốc của model vẫn nằm trong thư mục kết quả. |

**Thao tác khi trình bày.** Chọn **Dùng mẫu → MP3** rồi bấm **Nhận dạng**. Mở **Đối chiếu với lời đọc gốc** để kiểm tra lỗi. Ô gợi ý để trống theo mặc định. Mô hình xuất chữ thường và người dùng có thể bổ sung dấu câu trước khi tải TXT.

## Luồng gọi hàm và vị trí mã nguồn

Frontend và CLI cùng gọi hàm Python `transcribe_file`. Chạy demo chỉ cần một tiến trình Streamlit. Khi bấm **Nhận dạng**, trang đợi backend xử lý rồi hiển thị văn bản và nút tải TXT.

```mermaid
flowchart TD
    UI["Frontend · Streamlit"] --> P["transcribe_file · điều phối"]
    CLI["CLI · transcribe"] --> P
    P --> A["prepare_audio → load_audio"]
    A --> N["Chuẩn hóa mono 16 kHz và ghi dữ liệu lần chạy"]
    N -->|Có tín hiệu| M["Demo dùng Zipformer · CLI dùng Whisper"]
    N -->|Toàn mẫu bằng 0| Z["Văn bản rỗng"]
    M --> R["Ghi transcript.txt, transcript.json và run.json"]
    Z --> R
    R --> V["Frontend hiển thị hoặc CLI in kết quả"]
```

### 1. Chuẩn bị mô hình và dữ liệu

Demo nạp bộ trọng số Zipformer và tệp từ vựng từ `models/ZipFormer-150M-CR-CTC-RNNT-6000h/`. CLI nạp checkpoint Whisper/PhoWhisper đã chọn. Khi các tệp đã có trên máy, cả hai nhánh có thể chép lời cục bộ. Với CLI, dùng `--local-files-only` để yêu cầu chỉ đọc trọng số có sẵn. Các lệnh cài mô hình và khởi động giao diện nằm trong [README](../README.md).

Người dùng có thể đưa thẳng bản thu của mình vào ứng dụng. Để chuẩn bị mẫu có đáp án, script FLEURS tải phần dữ liệu tiếng Việt đã chọn, kiểm tra kích thước và SHA-256 của tệp Parquet, rồi xuất từng cặp WAV và lời gốc TXT cùng danh mục JSONL. Giao diện chỉ đọc TXT của mẫu khi hiển thị mục đối chiếu sau nhận dạng. [Script chuẩn bị FLEURS](../backend/scripts/download_fleurs_vi.py)

### 2. Chọn tệp và bắt đầu một lần chạy

| Điểm vào | Thao tác | Lời gọi và kết quả |
|---|---|---|
| Streamlit | Chọn mẫu hoặc tải WAV/MP3/MP4 lên, nghe hoặc xem lại, nhập cụm từ gợi ý nếu cần rồi bấm **Nhận dạng**. | Tệp mẫu được đọc tại chỗ. Tệp tải lên được ghi vào thư mục tạm trong lần xử lý. Trang gọi `transcribe_file(..., engine="zipformer", threads=2, max_duration=300)`. |
| CLI | Chạy `python -m asr_engine transcribe data/media_smoke/sample.mp3 --model models/PhoWhisper-small-clean --local-files-only` từ thư mục gốc bằng môi trường đã cài dự án. | CLI gọi cùng hàm `transcribe_file`, dùng nhánh Whisper. Mặc định là `vinai/PhoWhisper-small`, tối đa 600 giây. Kết quả in ra gồm văn bản, thời gian và đường dẫn thư mục. |

Cả hai điểm vào giới hạn 100 MiB mỗi tệp. Để kiểm tra từng bước qua CLI, `doctor` báo môi trường, `inspect` đọc âm thanh và in thông số, còn `prepare` ghi bộ tệp chuẩn hóa rồi dừng ở trạng thái `prepared`. [Giao diện Streamlit](../frontend/app.py) · [Các lệnh CLI](../backend/asr_engine/cli.py)

### 3. Giải mã và chuẩn hóa âm thanh

1. `transcribe_file` gọi `prepare_audio`, rồi `prepare_audio` gọi `load_audio`. Backend kiểm tra đường dẫn, phần mở rộng, kích thước và từ chối tệp rỗng.
2. Với WAV, SciPy đọc mẫu và tần số gốc. Backend chuyển mẫu sang số thực, lấy trung bình các kênh nếu là âm thanh đa kênh và lấy mẫu lại ở 16 kHz khi cần. Với MP3/MP4, FFmpeg giải mã trực tiếp thành PCM 16 bit, một kênh, 16 kHz. Với MP4, backend lấy track âm thanh đầu tiên và giữ độ trễ đầu track để các mốc thời gian khớp với video.
3. Backend kiểm tra thời lượng sau giải mã và tính hợp lệ của mẫu. Tín hiệu được lượng tử hóa về PCM 16 bit rồi chuyển thành mảng số thực cho bộ nhận dạng. Bước này chuẩn hóa cách biểu diễn âm thanh. Mức âm lượng thực tế của bản thu được đo bằng RMS, biên độ đỉnh và tỷ lệ mẫu sát toàn thang. [Mã xử lý âm thanh](../backend/asr_engine/app/audio.py)
4. Khi đã đọc được tín hiệu, `prepare_audio` tạo thư mục riêng có mã lần chạy gồm thời gian UTC và hậu tố ngẫu nhiên. Hàm ghi âm thanh chuẩn hóa, hình dạng sóng, thông số và trạng thái `prepared`. Khi tiếp tục chép lời, `transcribe_file` cập nhật trạng thái sang `processing`. [Hàm điều phối](../backend/asr_engine/app/pipeline.py)

### 4. Từ tín hiệu đến văn bản

Nếu toàn bộ mẫu chuẩn hóa bằng 0, backend trả văn bản rỗng, danh sách đoạn rỗng và cảnh báo, sau đó hoàn tất lần chạy. Âm thanh nhỏ hoặc có tiếng nền vẫn đi vào bộ nhận dạng nếu còn mẫu khác 0.

**Nhánh Zipformer trên giao diện**

1. Backend nạp ba thành phần ONNX INT8 gồm encoder, decoder và joiner. Từ `bpe.model`, SentencePiece cung cấp bảng token để sherpa-onnx giải mã. Cụm từ người dùng nhập được chuẩn hóa thành từ gợi ý cho bộ giải mã.
2. Nếu phần âm thanh còn lại dài hơn 21 giây, backend tìm khung 100 ms có năng lượng thấp nhất trong khoảng từ giây 15 đến 20 tính từ đầu phần đó. Hàm cắt tại giữa khung, rồi lặp lại từ điểm cắt. Các cửa sổ nối tiếp nhau và bao phủ hết bản thu. Với cửa sổ ngắn hơn 0,5 giây, backend đệm thêm số 0 khi đưa vào mô hình.
3. Mỗi cửa sổ được giải mã trên CPU bằng `modified_beam_search`, với tối đa bốn phương án đang xét. Nếu có khoảng từ 3 giây trở lên giữa hai token mà vẫn còn tín hiệu âm thanh, backend có thể thử chia cửa sổ ở một điểm năng lượng thấp và giải mã lại hai phần. Backend lấy văn bản chữ thường của các cửa sổ có kết quả và ghép theo thứ tự. Trường `start` và `end` chỉ biên cửa sổ trên bản thu gốc. Ví dụ, một câu có khoảng im lặng đầu file vẫn có thể mang mốc bắt đầu 0 giây. [Bộ nhận dạng Zipformer](../backend/asr_engine/app/zipformer.py)

**Nhánh Whisper/PhoWhisper trên CLI**

1. Backend kiểm tra kiến trúc checkpoint, nạp bộ xử lý và trọng số qua Transformers. Với `--device auto`, chương trình dùng CUDA nếu khả dụng, nếu không thì dùng CPU.
2. Bộ xử lý tạo đặc trưng âm thanh và mặt nạ từ toàn bộ bản thu. Whisper sinh văn bản với ngôn ngữ `vi`, tác vụ `transcribe` và cơ chế xử lý bản ghi dài của Whisper. Nếu có `--vocabulary`, các từ gợi ý được mã hóa thành prompt đầu vào.
3. Backend giải mã văn bản toàn file và kiểm tra các mốc đoạn do model ước lượng. Với bản thu tối đa 30 giây có văn bản nhưng model đặt mốc ngoài thời lượng vượt dung sai, backend giữ văn bản, trả danh sách đoạn rỗng và ghi cảnh báo. [Bộ nhận dạng Whisper](../backend/asr_engine/app/recognizer.py)

### 5. Lưu kết quả và xử lý lỗi

Giao diện ghi vào `outputs/demo/<run_id>/`. CLI mặc định ghi vào `outputs/<run_id>/` và cho đổi thư mục cha bằng `--output-dir`.

| Tệp theo lần chạy | Dùng để làm gì |
|---|---|
| `normalized.wav` | Nghe tín hiệu mono 16 kHz sau chuẩn hóa, trước khi bộ nhận dạng chia cửa sổ hoặc trích đặc trưng. |
| `waveform.svg` | Xem biên độ âm thanh dọc theo bản thu. |
| `audio.json` | Kiểm tra thời lượng, số mẫu, bộ giải mã, mức tín hiệu và SHA-256 của tệp nguồn. |
| `run.json` | Xem trạng thái mới nhất. Một lần chép lời thành công đi qua `prepared → processing → ready`. |
| `transcript.txt` | Đọc văn bản gốc do mô hình sinh ra. |
| `transcript.json` | Đọc văn bản, các đoạn, thông tin mô hình, thông số âm thanh, thời gian và cảnh báo. Khi mô hình đã chạy, kết quả còn ghi cấu hình giải mã. |

Nếu tệp sai định dạng, vượt giới hạn hoặc giải mã thất bại, `load_audio` báo lỗi trước khi tạo thư mục lần chạy. Nếu gặp lỗi nhận dạng hoặc lỗi I/O được bắt ở bước xuất transcript, backend xóa tệp transcript ghi dở, cập nhật `failed` kèm lý do trong `run.json` rồi báo đường dẫn lỗi. Streamlit hiện thông báo trên trang. CLI in lỗi ra luồng lỗi chuẩn và trả mã 2. [Xử lý trạng thái](../backend/asr_engine/app/pipeline.py)

### 6. Nghe lại, sửa chữ và đối chiếu

Sau khi nhận kết quả, giao diện hiển thị văn bản, thời lượng audio và tổng thời gian xử lý. Người dùng có thể nghe `normalized.wav`, mở lời gốc nếu đang dùng mẫu, rồi sửa chữ. Nút **Tải bản TXT** lấy nội dung đang có trong ô sửa. Hai tệp transcript trong thư mục lần chạy lưu đầu ra gốc của model để có thể đánh giá lại.

Ví dụ, lần chạy `20261119T071157-44943f10` dùng Zipformer trên `data/media_smoke/sample.mp3` dài 14,94 giây, với ô gợi ý trống. Lời gốc chứa “hươu cao cổ” và “lại gần xe”, còn model chép “hưu cao cổ” và “để gần xe”. Có thể lần theo cùng một mã thư mục để nghe tín hiệu, đọc hai cụm sai trong bản chép và xác nhận model đã chạy. [Lời gốc](../data/fleurs_vi_clean/audio/validation/000000_1594.txt) · [Tín hiệu sau chuẩn hóa](../outputs/demo/20261119T071157-44943f10/normalized.wav) · [Kết quả và cấu hình](../outputs/demo/20261119T071157-44943f10/transcript.json)

## Kiểm tra nguyên nhân nghe nhầm

Đối chứng trên FLEURS vi_vn validation dùng 3 bản thu của câu 1594 và 9 câu khác chọn với seed 2026. Mọi lần chạy để trống gợi ý. WER dưới đây là tổng khoảng cách chỉnh sửa chia cho tổng số đơn vị trong lời gốc, sau khi chuẩn hóa Unicode, viết thường và bỏ dấu câu. CER dùng cùng văn bản, bỏ khoảng trắng.

| Điều kiện trên cùng 12 WAV | WER | CER |
|---|---:|---:|
| Zipformer 150M INT8, demo hiện tại | 11/342 (3,22%) | 21/1173 (1,79%) |
| PhoWhisper-small, cấu hình CLI | 22/342 (6,43%) | 54/1173 (4,60%) |
| Tăng gain tối đa 12 dB, giữ đỉnh dưới toàn thang | 23/342 (6,73%) | 56/1173 (4,77%) |
| Cùng checkpoint, padding 30 giây và giải mã chỉ lấy chữ | 22/342 (6,43%) | 55/1173 (4,69%) |

Kết quả từng WAV của demo nằm trong `outputs/audit/zipformer-150m-fleurs-v1.jsonl`. Trên MP3 mẫu, Zipformer 150M chép đúng “voi” và “xe”, nhưng chép “hươu” thành “hưu” và “lại” thành “để”. Bản PhoWhisper-medium đã ghi nhận cũng sai hai đơn vị trên MP3 này. Tập kiểm tra gồm giọng đọc FLEURS, chưa đại diện cho hội thoại thu bằng micro thực tế.

Các phép thử dưới đây dùng PhoWhisper trước khi demo chuyển sang Zipformer. Trên năm bản ghi đầu của tập validation, PhoWhisper-small có 11 lỗi trên 150 đơn vị và PhoWhisper-medium có 12. Trên MP3, Small nhận “voi” thành “vôi”, “hươu” thành “hũ” và “xe” thành “xa”. Medium nhận đúng “voi” và “hươu cao cổ”, nhưng chép “lại gần xe” thành “đã gần xa”.

Mẫu demo dài đủ 239.040 mẫu ở 16 kHz, đỉnh −15,4 dBFS, RMS −30,6 dBFS, không có mẫu sát toàn thang. Nhận dạng trực tiếp float WAV gốc, qua pipeline PCM16, qua MP3, qua MP4 và sau khi tăng 12 dB đều cho cùng câu sai 3 từ. Không có timeout trong những lượt này. Khi thêm nhiễu trắng nhân tạo ở SNR 5 dB, lỗi tăng lên 6/34. Kết quả này minh họa ảnh hưởng của nhiễu, không đo được SNR của micro gốc. Dấu hiệu rè hoặc méo đã có trước khi lưu file cần đối chiếu bằng nghe bản gốc và tín hiệu sau chuẩn hóa.

Khi giữ nguyên 3 WAV của cùng câu và chỉ đổi checkpoint, Small có 8/102 lỗi và Medium có 4/102. Điều này cho thấy lựa chọn engine ảnh hưởng đến lỗi trên nhóm này. Ba bản thu đều là một câu nên không thể dùng chúng để xếp hạng model cho mọi người nói. Để chọn engine cho demo thực tế, chấm thêm các giọng, micro và nội dung đại diện, dành riêng một tập cuối để xác nhận.

Để chấm nhánh Whisper/PhoWhisper trên một file có lời chép tay, chạy từ thư mục gốc bằng Python của dự án. Script dùng lời gốc để đếm lỗi sau nhận dạng. Mỗi dòng JSONL lưu kết quả của một điều kiện thử. Chọn đường dẫn đầu ra mới cho mỗi lần chấm. [Script đánh giá](../backend/scripts/audit_asr.py)

```bash
python backend/scripts/audit_asr.py --file ban-thu.wav --reference loi-goc.txt \
  --output outputs/audit/ban-thu.jsonl
```

Để lặp lại phép đối chứng FLEURS, dùng `--parquet data/fleurs_vi_clean/parquet/validation-00000-of-00001.parquet` thay cho `--file` và `--reference`, với MP3/MP4 demo ở `data/media_smoke/`. Chi tiết từng lần chạy trên máy này nằm trong `outputs/audit/diagnostic-v1.jsonl` và `outputs/audit/medium-matched.jsonl`.

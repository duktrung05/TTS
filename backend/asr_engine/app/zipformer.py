"""Vietnamese offline transducer used by the web demo."""

from contextlib import contextmanager, nullcontext
from functools import partial
from importlib.metadata import version
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unicodedata

import numpy as np

from .audio import AudioData, SAMPLE_RATE
from .errors import ASRError


VAD_FRAME = 512


# Tìm điểm cắt êm nhất trong samples[start:end]: chia đoạn thành các khung 100 ms,
# chọn khung có năng lượng trung bình thấp nhất và trả về vị trí mẫu ở giữa khung đó.
def quietest_cut(samples, start, end):
    """Return the middle of the quietest 100 ms frame in samples[start:end]."""
    frame = SAMPLE_RATE // 10
    frames = samples[start:start + (end - start) // frame * frame].reshape(-1, frame)
    quietest = int(np.argmin(np.mean(frames ** 2, axis=1)))
    return start + quietest * frame + frame // 2


# Chia bản ghi dài thành các cửa sổ khoảng 15-20 giây, cắt ở chỗ êm nhất để hạn chế
# cắt ngang từ. Phần còn lại không quá 21 giây được giữ nguyên làm cửa sổ cuối.
# Trả về lần lượt từng cặp (start, end) tính theo mẫu.
def audio_windows(samples):
    # Shorter windows reduce dropped speech in long recordings with speaker changes.
    # Cut within a low-energy 100 ms interval and keep every original sample.
    start = 0
    while len(samples) - start > 21 * SAMPLE_RATE:
        end = quietest_cut(samples, start + 15 * SAMPLE_RATE, start + 20 * SAMPLE_RATE)
        yield start, end
        start = end
    yield start, len(samples)


# Phát hiện khả năng bị sót lời: tìm khoảng trống dài nhất (từ 3 giây) giữa hai token
# liên tiếp mà bên trong vẫn có âm thanh đủ lớn. Nếu có, trả về vị trí cắt êm nhất gần
# cuối khoảng trống để nhận dạng lại hai nửa; nếu không, trả về None.
def missed_speech_split(samples, timestamps):
    if len(timestamps) < 2:
        return None
    gaps = np.diff(timestamps)
    gap = int(np.argmax(gaps))
    if not 3 <= gaps[gap] <= len(samples) / SAMPLE_RATE:
        return None

    left, right = (round(timestamp * SAMPLE_RATE) for timestamp in timestamps[gap:gap + 2])
    frame = SAMPLE_RATE // 4
    interior = samples[left + frame:right - frame]
    interior_frames = interior[:len(interior) // frame * frame].reshape(-1, frame)
    # Ignore pauses without sustained audio and leave room for both subwindows.
    if np.count_nonzero(np.mean(interior_frames ** 2, axis=1) >= 10 ** (-45 / 10)) < 6:
        return None

    frame = SAMPLE_RATE // 10
    start = max(frame, right - 7 * frame)
    end = min(len(samples) - frame, right + frame)
    if end - start < frame:
        return None
    return quietest_cut(samples, start, end)


# Dùng Silero VAD kiểm tra đoạn âm thanh có tiếng nói hay không. Âm lượng được chuẩn hóa
# trước, sau đó đưa từng khối 512 mẫu vào VAD và dừng ngay khi phát hiện tiếng nói.
def has_speech(vad, samples):
    # Silero misses speech in quiet recordings, so give it a consistent level.
    peak = float(np.max(np.abs(samples), initial=0))
    if peak:
        samples = samples * (0.5 / peak)
    vad.reset()
    for start in range(0, len(samples), VAD_FRAME):
        block = samples[start:start + VAD_FRAME]
        vad.accept_waveform(np.pad(block, (0, VAD_FRAME - len(block))))
        if vad.is_speech_detected():
            return True
    return False


# Chuyển danh sách từ vựng ưu tiên (ngăn cách bằng dấu phẩy, chấm phẩy hoặc xuống dòng)
# sang định dạng hotword của sherpa-onnx: chuẩn hóa NFC, viết hoa, bỏ ký tự đặc biệt
# và nối các cụm bằng dấu "/".
def format_hotwords(vocabulary):
    # Only ordinary words reach the decoder's hotword syntax.
    phrases = [" ".join(re.findall(r"[^\W_]+", phrase)) for phrase in
               re.split(r"[,;\n]", unicodedata.normalize("NFC", vocabulary).upper())]
    return "/".join(filter(None, phrases))


# Nhận dạng một cửa sổ âm thanh. Trả về kết quả rỗng nếu không có tiếng nói; đoạn ngắn hơn
# 0,5 giây được đệm thêm khoảng lặng trước khi giải mã. Kết quả gồm văn bản và mốc thời gian.
def decode_window(recognizer, vad, samples, hotwords=""):
    # The transducer invents text for noise, so skip windows without speech.
    if not has_speech(vad, samples):
        return SimpleNamespace(text="", timestamps=[])
    # Transducers often emit the first token at zero even after a long silence.
    # Keep 120 ms of pre-roll and restore the absolute offset on every emission.
    speech = getattr(vad, "current_segment", None)
    onset = getattr(speech, "start", 0)
    offset = max(0, onset - round(.12 * SAMPLE_RATE)) if onset >= .3 * SAMPLE_RATE else 0
    samples = samples[offset:]
    stream = recognizer.create_stream(hotwords or None)
    if len(samples) < SAMPLE_RATE // 2:
        samples = np.pad(samples, (0, SAMPLE_RATE // 2 - len(samples)))
    stream.accept_waveform(SAMPLE_RATE, samples)
    recognizer.decode_stream(stream)
    result = stream.result
    if offset:
        return SimpleNamespace(text=result.text, tokens=result.tokens, durations=getattr(result, "durations", []),
                               timestamps=[t + offset / SAMPLE_RATE for t in result.timestamps])
    return result


# Kiểm tra thư viện và các tệp mô hình, sau đó nạp Zipformer cùng Silero VAD. Đây là context
# manager trả về hàm decode dùng lại được cho nhiều đoạn, nhưng không được gọi đồng thời.
# Lỗi khi nạp hoặc khi chạy trong khối with được chuyển thành ASRError.
@contextmanager
def open_zipformer(model_dir: Path, *, threads: int, vocabulary: str = ""):
    """Yield decode(samples, hotwords=...). It is stateful: do not call it concurrently."""
    try:
        import sentencepiece as spm
        import sherpa_onnx
    except (ImportError, OSError) as exc:
        raise ASRError("Cài các thư viện nhận dạng trong nhóm demo theo README.") from exc

    files = {
        "encoder": "encoder-epoch-11-avg-2.int8.onnx",
        "decoder": "decoder-epoch-11-avg-2.int8.onnx",
        "joiner": "joiner-epoch-11-avg-2.int8.onnx",
    }
    paths = {key: str(model_dir / name) for key, name in files.items()}
    vad_path = str(model_dir / "silero_vad.onnx")
    for path in (*paths.values(), vad_path):
        if not Path(path).is_file():
            raise ASRError(f"Thiếu {path}. Xem cách cài mô hình demo trong README.")
    try:
        with TemporaryDirectory() as tmp:
            tokenizer = spm.SentencePieceProcessor(model_file=str(model_dir / "bpe.model"))
            tokens = Path(tmp) / "tokens.txt"
            pieces = [tokenizer.id_to_piece(i) for i in range(tokenizer.get_piece_size())]
            tokens.write_text("".join(f"{piece} {i}\n" for i, piece in enumerate(pieces)), encoding="utf-8")
            # Always load the BPE scores so one recognizer can serve any hotword list.
            vocab = Path(tmp) / "bpe.vocab"
            vocab.write_text("".join(f"{piece}\t{tokenizer.get_score(i)}\n"
                                     for i, piece in enumerate(pieces)), encoding="utf-8")
            recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
                **paths, tokens=str(tokens), num_threads=threads, sample_rate=SAMPLE_RATE,
                decoding_method="modified_beam_search", max_active_paths=4,
                modeling_unit="bpe", bpe_vocab=str(vocab),
            )
            vad = sherpa_onnx.VoiceActivityDetector(sherpa_onnx.VadModelConfig(
                silero_vad=sherpa_onnx.SileroVadModelConfig(
                    model=vad_path, threshold=0.3, min_speech_duration=0.1, window_size=VAD_FRAME),
                sample_rate=SAMPLE_RATE,
            ), buffer_size_in_seconds=30)
            yield partial(decode_window, recognizer, vad, hotwords=format_hotwords(vocabulary))
    except (ImportError, ValueError, OSError, RuntimeError) as exc:
        raise ASRError(f"Không chạy được bộ nhận dạng Zipformer: {exc}") from exc


# Nhận dạng một cửa sổ và thử khôi phục phần lời bị sót. Nếu tìm được điểm cắt nghi sót lời,
# nhận dạng lại hai nửa và chỉ dùng kết quả mới khi cả hai có chữ và tổng cộng nhiều hơn ít
# nhất 3 từ. Trả về danh sách (vị trí đầu, vị trí cuối, văn bản chữ thường).
def _segments(result, offset, samples):
    text = result.text.strip().lower()
    if not text:
        return []
    origin = offset / SAMPLE_RATE
    limit = (offset + samples) / SAMPLE_RATE
    fallback = [{"text": text, "start": origin, "end": limit, "words": [], "timing": "window"}]
    tokens = getattr(result, "tokens", [])
    times = result.timestamps
    if not tokens or len(tokens) != len(times):
        return fallback
    if any(not np.isfinite(t) or t < 0 or t >= samples / SAMPLE_RATE for t in times) or any(
            b < a for a, b in zip(times, times[1:])):
        return fallback
    durations = getattr(result, "durations", []) or []
    words = []
    for i, (piece, t) in enumerate(zip(tokens, times)):
        token = piece.replace("▁", " ").lower()
        if not token.strip():
            continue
        start = origin + float(t)
        # Transducer emissions usually report onsets only. Bound the inferred tail
        # so a long pause does not become part of the preceding word.
        duration = durations[i] if len(durations) == len(tokens) else 0
        span = float(duration) if np.isfinite(duration) and duration > 0 else 0.2
        end = min(limit, start + span)
        if i + 1 < len(times):
            end = min(end, origin + float(times[i + 1]))
        if not words or token.startswith(" "):
            words.append({"text": token.strip(), "start": start, "end": end})
        else:
            words[-1]["text"] += token
            words[-1]["end"] = end
    if " ".join(w["text"] for w in words) != text:
        return fallback
    groups = []
    for word in words:
        if not groups or word["start"] - groups[-1][-1]["end"] >= 0.6 or groups[-1][-1]["text"].endswith((".", "?", "!")):
            groups.append([])
        groups[-1].append(word)
    return [{"text": " ".join(w["text"] for w in group), "start": group[0]["start"],
             "end": group[-1]["end"], "words": group, "timing": "token"} for group in groups]


def recognize_segments(decode, samples, offset=0):
    result = decode(samples)
    split = missed_speech_split(samples, result.timestamps) if result.text.strip() else None
    if split is not None:
        before, after = decode(samples[:split]), decode(samples[split:])
        if before.text.strip() and after.text.strip() and (
                len(before.text.split()) + len(after.text.split()) >= len(result.text.split()) + 3):
            return _segments(before, offset, split) + _segments(after, offset + split, len(samples) - split)
    return _segments(result, offset, len(samples))


# Hàm chính: chuyển toàn bộ âm thanh thành văn bản. Nạp mô hình (hoặc dùng decode đã nạp sẵn),
# nhận dạng từng cửa sổ, đổi vị trí mẫu sang giây rồi trả về văn bản, các phân đoạn,
# thông tin mô hình, cấu hình giải mã và thời gian xử lý.
def transcribe_zipformer(audio: AudioData, model_dir: Path, *, vocabulary: str, threads: int, decode=None):
    """Load the model for this call unless an already loaded decode is supplied."""
    started = time.perf_counter()
    segments = []
    model = nullcontext(decode) if decode else open_zipformer(model_dir, threads=threads)
    with model as decode:
        decode = partial(decode, hotwords=format_hotwords(vocabulary))
        loaded = time.perf_counter()
        for start, end in audio_windows(audio.samples):
            for segment in recognize_segments(decode, audio.samples[start:end], start):
                segments.append(dict(segment, segment_id=len(segments) + 1))
    elapsed = time.perf_counter() - loaded
    duration = audio.metadata["duration_seconds"]
    return {
        "text": " ".join(s["text"] for s in segments), "segments": segments,
        "language_code": "vi", "duration_seconds": duration,
        "model": {"id": model_dir.name, "local_checkpoint": str(model_dir.resolve()),
                  "runtime": "sherpa-onnx", "version": version("sherpa-onnx"), "device": "cpu"},
        "generation": {"decoding_method": "modified_beam_search", "max_active_paths": 4,
                       "threads": threads, "vocabulary": vocabulary, "vad": "silero"},
        "timings": {"model_load_seconds": loaded - started, "inference_seconds": elapsed,
                    "inference_rtf": elapsed / duration},
        "warnings": ["Token ends are estimates; segments marked window have no usable token alignment."],
    }

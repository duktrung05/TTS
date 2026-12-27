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


def quietest_cut(samples, start, end):
    """Return the middle of the quietest 100 ms frame in samples[start:end]."""
    frame = SAMPLE_RATE // 10
    frames = samples[start:start + (end - start) // frame * frame].reshape(-1, frame)
    quietest = int(np.argmin(np.mean(frames ** 2, axis=1)))
    return start + quietest * frame + frame // 2


def audio_windows(samples):
    # Shorter windows reduce dropped speech in long recordings with speaker changes.
    # Cut within a low-energy 100 ms interval and keep every original sample.
    start = 0
    while len(samples) - start > 21 * SAMPLE_RATE:
        end = quietest_cut(samples, start + 15 * SAMPLE_RATE, start + 20 * SAMPLE_RATE)
        yield start, end
        start = end
    yield start, len(samples)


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


def format_hotwords(vocabulary):
    # Only ordinary words reach the decoder's hotword syntax.
    phrases = [" ".join(re.findall(r"[^\W_]+", phrase)) for phrase in
               re.split(r"[,;\n]", unicodedata.normalize("NFC", vocabulary).upper())]
    return "/".join(filter(None, phrases))


def decode_window(recognizer, vad, samples, hotwords=""):
    # The transducer invents text for noise, so skip windows without speech.
    if not has_speech(vad, samples):
        return SimpleNamespace(text="", timestamps=[])
    stream = recognizer.create_stream(hotwords or None)
    if len(samples) < SAMPLE_RATE // 2:
        samples = np.pad(samples, (0, SAMPLE_RATE // 2 - len(samples)))
    stream.accept_waveform(SAMPLE_RATE, samples)
    recognizer.decode_stream(stream)
    return stream.result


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


def recognize_window(decode, samples):
    result = decode(samples)
    text = result.text.strip()
    if not text:
        return []

    split = missed_speech_split(samples, result.timestamps)
    if split is not None:
        before = decode(samples[:split]).text.strip()
        after = decode(samples[split:]).text.strip()
        if before and after and len(before.split()) + len(after.split()) >= len(text.split()) + 3:
            return [(0, split, before.lower()), (split, len(samples), after.lower())]
    return [(0, len(samples), text.lower())]


def transcribe_zipformer(audio: AudioData, model_dir: Path, *, vocabulary: str, threads: int, decode=None):
    """Load the model for this call unless an already loaded decode is supplied."""
    started = time.perf_counter()
    segments = []
    model = nullcontext(decode) if decode else open_zipformer(model_dir, threads=threads)
    with model as decode:
        decode = partial(decode, hotwords=format_hotwords(vocabulary))
        loaded = time.perf_counter()
        for start, end in audio_windows(audio.samples):
            for left, right, text in recognize_window(decode, audio.samples[start:end]):
                segments.append({"segment_id": len(segments) + 1, "text": text,
                                 "start": (start + left) / SAMPLE_RATE,
                                 "end": (start + right) / SAMPLE_RATE})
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
        "warnings": ["Segment times are audio window boundaries."],
    }

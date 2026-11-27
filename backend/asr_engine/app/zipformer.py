"""Vietnamese offline transducer used by the Streamlit demo."""

from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
import unicodedata

import numpy as np

from .audio import AudioData, SAMPLE_RATE
from .errors import ASRError


def audio_windows(samples):
    # Bound encoder memory on long uploads. Cut within a low-energy 100 ms
    # interval, and keep every original sample on exactly one side of the cut.
    start = 0
    frame = SAMPLE_RATE // 10
    while len(samples) - start > 31 * SAMPLE_RATE:
        search = start + 25 * SAMPLE_RATE
        frames = samples[search:start + 30 * SAMPLE_RATE].reshape(-1, frame)
        quietest = int(np.argmin(np.mean(frames ** 2, axis=1)))
        end = search + quietest * frame + frame // 2
        yield start, end
        start = end
    yield start, len(samples)


def transcribe_zipformer(audio: AudioData, model_dir: Path, *, vocabulary: str, threads: int):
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
    for path in paths.values():
        if not Path(path).is_file():
            raise ASRError(f"Thiếu {path}. Xem cách cài mô hình demo trong README.")
    # Only ordinary words reach the decoder's hotword syntax.
    phrases = [" ".join(re.findall(r"[^\W_]+", phrase)) for phrase in
               re.split(r"[,;\n]", unicodedata.normalize("NFC", vocabulary).upper())]
    hotwords = "/".join(filter(None, phrases))
    started = time.perf_counter()
    segments = []
    try:
        with TemporaryDirectory() as tmp:
            tokenizer = spm.SentencePieceProcessor(model_file=str(model_dir / "bpe.model"))
            tokens = Path(tmp) / "tokens.txt"
            pieces = [tokenizer.id_to_piece(i) for i in range(tokenizer.get_piece_size())]
            tokens.write_text("".join(f"{piece} {i}\n" for i, piece in enumerate(pieces)), encoding="utf-8")
            options = {}
            if hotwords:
                vocab = Path(tmp) / "bpe.vocab"
                vocab.write_text("".join(f"{piece}\t{tokenizer.get_score(i)}\n"
                                         for i, piece in enumerate(pieces)), encoding="utf-8")
                options.update(modeling_unit="bpe", bpe_vocab=str(vocab))
            recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
                **paths, tokens=str(tokens), num_threads=threads, sample_rate=SAMPLE_RATE,
                decoding_method="modified_beam_search", max_active_paths=4, **options,
            )
            loaded = time.perf_counter()
            for start, end in audio_windows(audio.samples):
                stream = recognizer.create_stream(hotwords or None)
                samples = audio.samples[start:end]
                if len(samples) < SAMPLE_RATE // 2:
                    samples = np.pad(samples, (0, SAMPLE_RATE // 2 - len(samples)))
                stream.accept_waveform(SAMPLE_RATE, samples)
                recognizer.decode_stream(stream)
                text = stream.result.text.strip().lower()
                if text:
                    segments.append({"segment_id": len(segments) + 1, "text": text,
                                     "start": start / SAMPLE_RATE, "end": end / SAMPLE_RATE})
    except (ImportError, ValueError, OSError, RuntimeError) as exc:
        raise ASRError(f"Không chạy được bộ nhận dạng Zipformer: {exc}") from exc
    elapsed = time.perf_counter() - loaded
    duration = audio.metadata["duration_seconds"]
    return {
        "text": " ".join(s["text"] for s in segments), "segments": segments,
        "language_code": "vi", "duration_seconds": duration,
        "model": {"id": model_dir.name, "local_checkpoint": str(model_dir.resolve()),
                  "runtime": "sherpa-onnx", "version": sherpa_onnx.__version__, "device": "cpu"},
        "generation": {"decoding_method": "modified_beam_search", "max_active_paths": 4,
                       "threads": threads, "vocabulary": vocabulary},
        "timings": {"model_load_seconds": loaded - started, "inference_seconds": elapsed,
                    "inference_rtf": elapsed / duration},
        "warnings": ["Segment times are audio window boundaries."],
    }

"""Paired, offline ASR audit. References are used only for scoring."""
import argparse
import io
import json
import math
from pathlib import Path
import random
import re
import tempfile
import time
import unicodedata

import numpy as np
from scipy.io import wavfile

from asr_engine.app.audio import AudioData, SAMPLE_RATE, load_audio, signal_levels
from asr_engine.app.recognizer import WhisperRecognizer


def units(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold())


def distance(a, b):
    costs = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(costs[j] + 1, row[-1] + 1, costs[j - 1] + (x != y)))
        costs = row
    return costs[-1]


def db(value):
    return 20 * math.log10(value) if value > 0 else None


def standard_decode(model, audio):
    # Independent short-file path: standard Whisper padding and text-only decoding.
    if len(audio.samples) > SAMPLE_RATE * 30:
        raise ValueError("Short-file control requires at most 30 seconds")
    inputs = model.processor(audio.samples, sampling_rate=SAMPLE_RATE, return_tensors="pt",
                             padding="max_length", return_attention_mask=True)
    with model.torch.inference_mode():
        ids = model.model.generate(**inputs.to(model.device), language="vi", task="transcribe",
                                   return_timestamps=False, do_sample=False, num_beams=1,
                                   no_repeat_ngram_size=10, max_new_tokens=440)
    return model.processor.batch_decode(ids, skip_special_tokens=True)[0].strip()


def score(model, output, ref, name, audio, *, standard=False, **details):
    record = dict(condition=name, reference=ref,
                  model=model.model_id, seconds=len(audio.samples) / SAMPLE_RATE,
                  **signal_levels(audio.samples), **details)
    started = time.perf_counter()
    try:
        if standard:
            text = standard_decode(model, audio)
        else:
            result = model.transcribe(audio)
            text = result["text"]
            record["warnings"] = result["warnings"]
        a, b = units(ref), units(text)
        ca, cb = "".join(a), "".join(b)
        record.update(text=text, word_errors=distance(a, b), words=len(a),
                      char_errors=distance(ca, cb), chars=len(ca))
    except Exception as exc:
        record["error"] = str(exc)
    record["inference_wall_s"] = round(time.perf_counter() - started, 3)
    print(json.dumps(record, ensure_ascii=False, allow_nan=False), file=output, flush=True)
    print(details.get("row", "file"), name, record.get("word_errors", record.get("error")), flush=True)


def louder(audio):
    peak = float(np.max(np.abs(audio.samples)))
    gain_db = max(0, min(12, -1 - db(peak))) if peak else 0
    return AudioData(audio.samples * 10 ** (gain_db / 20), audio.metadata), gain_db


def audit_file(args, output):
    reference = args.reference.read_text(encoding="utf-8").strip()
    if not units(reference):
        raise ValueError("Cần lời chép tay để đo WER và CER.")
    audio = load_audio(args.file)
    model = WhisperRecognizer(str(args.model), local_files_only=True, device="cpu")
    score(model, output, reference, "original", audio, source=str(args.file))
    if not args.baseline_only:
        amplified, gain_db = louder(audio)
        score(model, output, reference, "gain", amplified, gain_db=gain_db)
        if len(audio.samples) <= 30 * SAMPLE_RATE:
            score(model, output, reference, "standard", audio, standard=True)


def audit(args, output):
    import pyarrow.parquet as pq

    shard = pq.ParquetFile(args.parquet)
    meta = shard.read(columns=["id", "num_samples"]).to_pylist()
    target_id = meta[0]["id"]
    matched = [i for i, r in enumerate(meta) if r["id"] == target_id]
    previously_tested = {m["id"] for m in meta[:5]}
    pool = [i for i, r in enumerate(meta) if r["id"] not in previously_tested
            and r["num_samples"] <= SAMPLE_RATE * 30]
    random.Random(2026).shuffle(pool)
    selected = set(matched)
    seen = {target_id}
    for i in pool:
        if len(selected) >= len(matched) + args.extra:
            break
        if meta[i]["id"] not in seen:
            selected.add(i)
            seen.add(meta[i]["id"])

    model = WhisperRecognizer(str(args.model), local_files_only=True, device="cpu")
    def run(index, ref, name, audio, **kwargs):
        score(model, output, ref, name, audio, row=index, sentence_id=meta[index]["id"], **kwargs)

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "input.wav"
        index = -1
        for batch in shard.iter_batches(batch_size=8, columns=["audio", "raw_transcription"]):
            for row in batch.to_pylist():
                index += 1
                if index not in selected:
                    continue
                blob = row["audio"]["bytes"]
                path.write_bytes(blob)
                audio = load_audio(path)
                rate, raw = wavfile.read(io.BytesIO(blob))
                assert rate == SAMPLE_RATE and raw.ndim == 1 and raw.dtype == np.float32
                assert len(audio.samples) == len(raw) == meta[index]["num_samples"]
                ref = row["raw_transcription"]
                def variant(samples):
                    return AudioData(samples.astype(np.float32), audio.metadata)
                run(index, ref, "wav", audio, max_pcm_error=float(np.max(np.abs(raw-audio.samples))))
                if args.baseline_only:
                    continue
                amplified, gain_db = louder(audio)
                run(index, ref, "gain", amplified, gain_db=gain_db)
                run(index, ref, "standard", audio, standard=True)
                if index != 0:
                    continue
                run(index, ref, "raw_float", variant(raw))
                for ext in ("mp3", "mp4"):
                    run(index, ref, ext, load_audio(args.media / f"sample.{ext}"))
                # Quantize a quiet recording to 16-bit PCM, as at the pipeline boundary.
                quiet = np.rint(audio.samples * 10**(-18/20) * 32768) / 32768
                run(index, ref, "quiet_-18dB", variant(quiet))
                noise = np.random.default_rng(2026).normal(size=len(raw))
                noise *= np.sqrt(np.mean(raw**2) / np.mean(noise**2)) * 10**(-5/20)
                run(index, ref, "white_noise_5dB_SNR", variant(np.clip(raw + noise, -1, 1)))
                threshold = np.max(np.abs(raw)) / 4
                run(index, ref, "hard_clip", variant(np.clip(raw, -threshold, threshold)),
                    clipped_percent=float(100*np.mean(np.abs(raw) > threshold)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--parquet", type=Path, help="FLEURS vi_vn validation shard")
    source.add_argument("--file", type=Path, help="A local WAV, MP3 or MP4 recording")
    parser.add_argument("--reference", type=Path, help="UTF-8 reference transcript for --file")
    parser.add_argument("--model", type=Path, default=Path("models/PhoWhisper-small-clean"))
    parser.add_argument("--media", type=Path, default=Path("data/media_smoke"))
    parser.add_argument("--extra", type=int, default=9)
    parser.add_argument("--baseline-only", action="store_true",
                        help="Run only the original WAVs, for a paired checkpoint comparison.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.file and not args.reference:
        parser.error("--file requires --reference")
    if args.extra < 0:
        parser.error("--extra must be non-negative")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        if args.file:
            audit_file(args, output)
        else:
            audit(args, output)

"""Disk-backed PCM and atomic minute checkpoints for a single local ASGI worker."""
import json
import math
import subprocess
import time
import wave
from functools import partial
from pathlib import Path

import numpy as np
from asr_engine.app.audio import SAMPLE_RATE, find_ffmpeg
from asr_engine.app.errors import ASRError
from asr_engine.app.zipformer import audio_windows, format_hotwords, recognize_segments
from backend.database import meetings
from .meeting import create

MAX_SECONDS = 7200
CHUNK = 60 * SAMPLE_RATE


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def normalize(source, folder):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise ASRError("Cần cài FFmpeg để xử lý bản ghi.")
    tmp = folder / "preparing.wav"
    cmd = [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-y", "-protocol_whitelist", "file,pipe",
           "-f", {".mp4":"mov", ".wav":"wav", ".mp3":"mp3"}[source.suffix]]
    if source.suffix == ".mp4":
        cmd += ["-copyts", "-start_at_zero"]
    cmd += ["-i", str(source), "-map", "0:a:0", "-af", "aresample=16000:async=1:first_pts=0",
            "-ac", "1", "-ar", str(SAMPLE_RATE), "-t", str(MAX_SECONDS + 1), "-c:a", "pcm_s16le", str(tmp)]
    try:
        result = subprocess.run(cmd, stderr=subprocess.PIPE, timeout=1800)
        if result.returncode:
            raise ASRError("FFmpeg không đọc được bản ghi.")
        with wave.open(str(tmp)) as wav:
            if not 0 < wav.getnframes() <= MAX_SECONDS * SAMPLE_RATE:
                raise ASRError("Bản ghi rỗng hoặc dài hơn 120 phút.")
        tmp.replace(folder / "normalized.wav")
    finally:
        tmp.unlink(missing_ok=True)


def run(folder, decode):
    manifest = folder / "job.json"
    job = read(manifest)
    started = time.monotonic()
    try:
        job.update(status="processing", error=None)
        write(manifest, job)
        wav = folder / "normalized.wav"
        if not wav.exists():
            normalize(folder / job["source"], folder)
        chunks = folder / "chunks"
        chunks.mkdir(exist_ok=True)
        segments = []
        energy = peak = near = 0
        model = partial(decode, hotwords=format_hotwords(job["vocabulary"]))
        with wave.open(str(wav)) as stream:
            frames = stream.getnframes()
            job["duration"] = frames / SAMPLE_RATE
            write(manifest, job)
            for start in range(0, frames, CHUNK):
                checkpoint = chunks / f"{start}.json"
                if checkpoint.exists():
                    part = read(checkpoint)
                else:
                    stream.setpos(start)
                    block = np.frombuffer(stream.readframes(CHUNK), dtype="<i2").astype(np.float32) / 32768
                    maximum = float(np.max(np.abs(block)))
                    found = []
                    if maximum:
                        for a, b in audio_windows(block):
                            found.extend(recognize_segments(model, block[a:b], start + a))
                    part = {"segments": found, "energy": float(np.sum(block * block, dtype=np.float64)),
                            "peak": maximum, "near": int(np.count_nonzero(np.abs(block) >= .999))}
                    write(checkpoint, part)
                segments.extend(part["segments"])
                energy += part["energy"]
                peak = max(peak, part["peak"])
                near += part["near"]
                job["processed"] = min(frames, start + CHUNK) / SAMPLE_RATE
                write(manifest, job)
        for i, seg in enumerate(segments, 1):
            seg["segment_id"] = i
        elapsed = time.monotonic() - started
        result = {"segments": segments, "text": " ".join(s["text"] for s in segments),
                  "duration_seconds": job["duration"], "timings": {"total_seconds": elapsed},
                  "audio": {"rms_dbfs": 10 * math.log10(energy / frames) if energy else None,
                            "peak_dbfs": 20 * math.log10(peak) if peak else None,
                            "near_rail_percent": 100 * near / frames, "digital_silence": not peak}}
        write(folder / "transcript.json", result)
        (folder / "transcript.txt").write_text(result["text"] + "\n", encoding="utf-8")
        if not meetings.get(folder.name):
            create(result, folder, job["title"], job["speakers"])
        job.update(status="ready", processing_seconds=elapsed)
        write(manifest, job)
        (folder / job["source"]).unlink(missing_ok=True)
    except Exception as exc:
        job.update(status="failed", error=str(exc))
        write(manifest, job)

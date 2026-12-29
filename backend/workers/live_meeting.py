"""Keep the normalized live mix and a journal of decoded windows on disk."""
from datetime import datetime, timezone
from uuid import uuid4
import json
import wave
from asr_engine.app.audio import SAMPLE_RATE
from .long_audio import read, write
from .meeting import create
from backend.database import meetings


class LiveMeeting:
    def __init__(self, runs):
        key = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
        self.folder = runs / key
        self.folder.mkdir(parents=True)
        self.job = {"id": key, "title": "Phiên thu " + key, "status": "recording", "kind": "live",
                    "processed": 0, "duration": None}
        self.wav = wave.open(str(self.folder / "normalized.wav"), "wb")
        self.wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        self.journal = (self.folder / "live.jsonl").open("w", encoding="utf-8")
        write(self.folder / "job.json", self.job)

    def append(self, pcm, segments):
        self.wav.writeframes(pcm)
        self.journal.write(json.dumps(segments, ensure_ascii=False) + "\n")
        self.journal.flush()
        self.job["processed"] += len(pcm) / (2 * SAMPLE_RATE)
        write(self.folder / "job.json", self.job)

    def close(self):
        self.wav.close()
        self.journal.close()
        finalize(self.folder)


def finalize(folder):
    job = read(folder / "job.json")
    segments = []
    with (folder / "live.jsonl").open(encoding="utf-8") as lines:
        for line in lines:
            if line.endswith("\n"):
                segments.extend(json.loads(line))
    for i, s in enumerate(segments, 1):
        s["segment_id"] = i
    with wave.open(str(folder / "normalized.wav")) as wav:
        duration = wav.getnframes() / SAMPLE_RATE
    result = {"duration_seconds": duration, "segments": segments, "text": " ".join(s["text"] for s in segments)}
    write(folder / "transcript.json", result)
    if not meetings.get(folder.name):
        create(result, folder, job["title"], 0)
    write(folder / "job.json", dict(job, status="ready", duration=duration, processed=duration))

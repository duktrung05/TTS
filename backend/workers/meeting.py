from datetime import datetime, timezone
from backend.database import meetings
from backend.services import action_extraction, alignment, diarization, summarization


def create(result, folder, title, speaker_count):
    raw = result["segments"]
    speakers = diarization.estimate(folder / "normalized.wav", raw, speaker_count)
    segments = alignment.align(raw, speakers)
    meeting = {"id": folder.name, "title": title, "created": datetime.now(timezone.utc).isoformat(),
               "duration": result["duration_seconds"], "segments": segments,
               "summary": summarization.summarize(segments), "audio_url": f"/api/audio/{folder.name}"}
    meetings.save(meeting, action_extraction.extract(segments))
    return meetings.get(folder.name)

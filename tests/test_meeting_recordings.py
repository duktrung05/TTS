import base64
from pathlib import Path
from types import SimpleNamespace
import wave

import numpy as np
import pytest
from starlette.testclient import TestClient
from asr_engine.app.zipformer import recognize_segments
from backend.database import meetings
from backend.workers import long_audio
from frontend import live_app


def test_tokens_form_words_and_split_at_pauses():
    result = SimpleNamespace(text="xin chào bạn", tokens=[" X", "IN", " CHÀO", " BẠN"],
                             timestamps=[0.2, 0.3, 0.6, 1.8])
    segments = recognize_segments(lambda _: result, np.zeros(32000), 16000)
    assert [s["text"] for s in segments] == ["xin chào", "bạn"]
    assert segments[0]["start"] == pytest.approx(1.2)
    assert segments[1]["words"][0]["start"] == pytest.approx(2.8)
    result.timestamps = [1, 0.5]
    assert recognize_segments(lambda _: result, np.zeros(32000))[0]["timing"] == "window"


def test_resume_reuses_committed_chunk(tmp_path, monkeypatch):
    folder = tmp_path / "job"
    folder.mkdir()
    monkeypatch.setattr(meetings, "STORAGE", tmp_path / "db")
    monkeypatch.setattr(long_audio, "CHUNK", 16000)
    with wave.open(str(folder / "normalized.wav"), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(np.ones(48000, dtype="<i2").tobytes())
    long_audio.write(folder / "job.json", {"source":"source.wav", "title":"Test", "speakers":0, "vocabulary":""})
    calls = []
    def decode(samples, **kw):
        calls.append(len(samples))
        if len(calls) == 2:
            raise RuntimeError("interrupted")
        return SimpleNamespace(text="test", timestamps=[])
    long_audio.run(folder, decode)
    assert long_audio.read(folder / "job.json")["processed"] == 1
    long_audio.run(folder, decode)
    assert len(calls) == 4
    assert [s["start"] for s in meetings.get(folder.name)["segments"]] == [0,1,2]


def test_private_live_journal_edit_and_delete(tmp_path, monkeypatch):
    monkeypatch.setenv("MEETING_PASSWORD", "test")
    monkeypatch.setattr(meetings, "STORAGE", tmp_path / "db")
    monkeypatch.setattr(live_app, "RUNS", tmp_path / "runs")
    from contextlib import contextmanager
    @contextmanager
    def fake(*args, **kwargs):
        yield lambda samples, **kw: SimpleNamespace(text="xin chào", timestamps=[])
    monkeypatch.setattr(live_app, "open_zipformer", fake)
    with TestClient(live_app.app) as c:
        assert c.get("/api/meetings").status_code == 401
        c.headers["authorization"] = "Basic " + base64.b64encode(b"meeting:test").decode()
        headers = {"origin":"http://testserver"}
        with c.websocket_connect("/live/ws?save=1", headers=headers) as ws:
            ws.send_bytes(np.ones(1600, dtype="<i2").tobytes())
            ws.send_text("finish")
            assert ws.receive_json()["type"] == "segment"
            mid = ws.receive_json()["meeting_id"]
        url = "/api/meetings/" + mid
        change = {"speaker_name":"Trung", "speaker_id":"speaker_01", "edited_text":"Xin chào!", "is_bookmarked":True}
        assert c.patch(url + "/segments/1", json=change, headers=headers).is_success
        saved = c.get(url).json()["segments"][0]
        assert saved["original_text"] == "xin chào"
        for key, value in change.items():
            assert saved[key] == value
        assert c.delete(url, headers=headers).is_success
        assert c.get(url).status_code == c.get("/api/audio/" + mid).status_code == 404
        assert not (live_app.RUNS / mid).exists()

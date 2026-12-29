import io
import wave
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("httpx")
pytest.importorskip("starlette")
from starlette.testclient import TestClient
from backend.database import meetings
from backend.main import app
from frontend import live_app


def test_saved_meeting_workflow(tmp_path, monkeypatch):
    monkeypatch.setenv("MEETING_PASSWORD", "test-only")

    @contextmanager
    def model(*args, **kwargs):
        yield lambda samples, **kw: SimpleNamespace(text="LAN SẼ GỬI BÁO CÁO", timestamps=[])

    monkeypatch.setattr(live_app, "open_zipformer", model)
    monkeypatch.setattr(live_app, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(meetings, "STORAGE", tmp_path / "storage")
    audio = io.BytesIO()
    with wave.open(audio, "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(np.full(16000, 1000, dtype="<i2").tobytes())
    origin = {"origin": "http://testserver"}
    with TestClient(app, headers={"authorization": "Basic bWVldGluZzp0ZXN0LW9ubHk="}) as client:
        response = client.post("/api/meetings?title=Demo&speakers=1", content=audio.getvalue(),
                               headers={**origin, "x-file-extension": ".wav"})
        assert response.status_code == 201, response.text
        m = response.json()
        path = "/api/meetings/" + m["id"]
        assert m["summary"] == ["Lan sẽ gửi báo cáo."]
        assert m["segments"][0]["speaker"] == "Người 1"
        assert m["tasks"][0]["done"] is False
        assert client.get(m["audio_url"]).status_code == 200
        assert client.patch(path + "/tasks/1", headers=origin, json={"done": True}).status_code == 200
        assert client.post("/api/meetings?title=Other", content=b"invalid",
                           headers={**origin, "x-file-extension": ".wav"}).status_code == 400
    with TestClient(app, headers={"authorization": "Basic bWVldGluZzp0ZXN0LW9ubHk="}) as client:
        assert [m["id"] for m in client.get("/api/meetings").json()] == [path.split("/")[-1]]
        assert client.get(path).json()["tasks"][0]["done"] is True
        reply = client.post(path + "/chat", headers=origin, json={"question": "Ai sẽ gửi báo cáo?"}).json()
        assert reply["sources"] == m["segments"]
        assert not client.post(path + "/chat", headers=origin, json={"question": "ngân sách"}).json()["sources"]
        assert client.patch(path + "/tasks/1", json={"done": False}).status_code == 403

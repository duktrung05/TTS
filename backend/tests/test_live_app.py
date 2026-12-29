"""HTTP and WebSocket behaviour with a fake recognizer; no model files are needed."""

from contextlib import contextmanager
import io
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest
from scipy.io import wavfile

pytest.importorskip("starlette")
pytest.importorskip("httpx")
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.database import meetings
from frontend import live_app
from asr_engine.app.audio import SAMPLE_RATE

ORIGIN = {"origin": "http://testserver"}
PACKET = 3200


@pytest.fixture
def server(tmp_path, monkeypatch):
    calls = SimpleNamespace(loads=0, windows=[], hotwords=[])

    monkeypatch.setenv("MEETING_PASSWORD", "test-only")

    @contextmanager
    def fake_model(_path, *, threads):
        calls.loads += 1

        def decode(samples, hotwords=""):
            calls.windows.append(np.array(samples))
            calls.hotwords.append(hotwords)
            return SimpleNamespace(text="XIN CHÀO", timestamps=[])

        yield decode

    monkeypatch.setattr(live_app, "open_zipformer", fake_model)
    monkeypatch.setattr(live_app, "RUNS", tmp_path)
    monkeypatch.setattr(meetings, "STORAGE", tmp_path / "storage")
    with TestClient(live_app.app, headers={"authorization": "Basic bWVldGluZzp0ZXN0LW9ubHk="}) as client:
        yield client, calls


def wav_bytes(seconds=1):
    stream = io.BytesIO()
    wavfile.write(stream, SAMPLE_RATE, np.full(seconds * SAMPLE_RATE, 1000, dtype=np.int16))
    return stream.getvalue()


def post(client, content, suffix=".wav", **headers):
    return client.post("/api/transcribe", content=content,
                       headers={**ORIGIN, "x-file-extension": suffix, **headers})


def stream_tab(client, pcm):
    data = pcm.astype("<i2").tobytes()
    messages = []
    with client.websocket_connect("/live/ws", headers=ORIGIN) as socket:
        for start in range(0, len(data), PACKET):
            socket.send_bytes(data[start:start + PACKET])
        socket.send_text("finish")
        while not messages or messages[-1]["type"] == "segment":
            messages.append(socket.receive_json())
    return messages


def test_browser_revalidates_interface_files(server):
    client, _ = server
    for path in ("/", "/live/", "/meetings/", "/live/styles.css", "/components/meetings.js", "/services/jobs.js"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"


def test_upload_is_titled_after_its_file(server):
    client, _ = server
    for name in ("H%E1%BB%8Dp%20d%E1%BB%B1%20%C3%A1n.v2.wav", ""):
        assert post(client, wav_bytes(), **{"x-file-name": name}).status_code == 200
    titles = {m["title"] for m in client.get("/api/meetings").json()}
    assert titles == {"Họp dự án.v2", "Bản chép từ tệp"}


def test_uploads_share_one_model_and_keep_their_own_hotwords(server):
    client, calls = server
    first = post(client, wav_bytes(), **{"x-vocabulary": "H%C3%A0%20N%E1%BB%99i"})
    second = post(client, wav_bytes())
    assert first.status_code == second.status_code == 200
    assert first.json()["text"] == "xin chào"
    assert client.get(first.json()["audio_url"]).status_code == 200
    assert calls.loads == 1
    assert calls.hotwords == ["HÀ NỘI", ""]


def test_upload_rejects_bad_requests(server):
    client, calls = server
    assert client.post("/api/transcribe", content=b"x", headers={"x-file-extension": ".wav"}).status_code == 403
    assert post(client, b"x", ".txt").status_code == 400
    assert post(client, b"not a wav").status_code == 400
    assert calls.windows == []


def test_oversized_upload_is_rejected(server, monkeypatch):
    monkeypatch.setattr(live_app, "MAX_UPLOAD", 100)
    assert post(server[0], wav_bytes()).status_code == 413


def test_tab_cuts_at_quietest_point_and_keeps_every_sample(server):
    client, calls = server
    pcm = np.full(8 * SAMPLE_RATE, 5000)
    # Too short to count as a pause, but the best place to cut.
    pcm[5 * SAMPLE_RATE:5 * SAMPLE_RATE + 1600] = 0
    messages = stream_tab(client, pcm)
    assert messages[-1] == {"type": "done", "limit": False}
    first, second = messages[:-1]
    assert 5 <= first["end"] <= 5.1
    assert second["start"] == first["end"] and second["end"] == 8
    np.testing.assert_array_equal(np.concatenate(calls.windows) * 32768, pcm)


def test_tab_cuts_early_on_a_pause_and_skips_digital_silence(server):
    client, calls = server
    pcm = np.full(5 * SAMPLE_RATE, 5000)
    pcm[4 * SAMPLE_RATE:] = 0
    messages = stream_tab(client, pcm)
    assert [m["type"] for m in messages] == ["segment", "done"]
    assert messages[0]["end"] == pytest.approx(4.3)
    assert len(calls.windows) == 1


def test_tab_stops_at_session_limit(server, monkeypatch):
    monkeypatch.setattr(live_app, "MAX_SESSION", 2 * SAMPLE_RATE)
    with server[0].websocket_connect("/live/ws", headers=ORIGIN) as socket:
        for _ in range(20):
            socket.send_bytes(np.full(1600, 5000, dtype="<i2").tobytes())
        assert socket.receive_json()["end"] == 2
        assert socket.receive_json() == {"type": "done", "limit": True}


@pytest.mark.parametrize("packet", [b"\0" * 3, b"\0" * (live_app.MAX_PACKET_BYTES + 2)])
def test_tab_rejects_malformed_packets(server, packet):
    with server[0].websocket_connect("/live/ws", headers=ORIGIN) as socket:
        socket.send_bytes(packet)
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 1003


def test_tab_rejects_other_origins(server):
    with pytest.raises(WebSocketDisconnect):
        with server[0].websocket_connect("/live/ws", headers={"origin": "http://evil.example"}):
            pass

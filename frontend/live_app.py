"""Serve file uploads and live tab transcription on the same port."""

from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.parse import unquote

import numpy as np
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect, Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from asr_engine.app.audio import SAMPLE_RATE
from asr_engine.app.errors import ASRError
from asr_engine.app.pipeline import transcribe_file
from asr_engine.app.zipformer import open_zipformer, quietest_cut, recognize_window


ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / "models/ZipFormer-150M-CR-CTC-RNNT-6000h"
WEB = ROOT / "frontend/live"
RUNS = ROOT / "outputs/demo"
MAX_UPLOAD = 100 * 1024**2
FORMATS = {".wav", ".mp3", ".mp4"}
MIN_WINDOW = 4 * SAMPLE_RATE
MAX_WINDOW = 6 * SAMPLE_RATE
MAX_SESSION = 300 * SAMPLE_RATE
QUIET_SAMPLES = 3 * SAMPLE_RATE // 10
MAX_PACKET_BYTES = 2 * SAMPLE_RATE // 4


@asynccontextmanager
async def lifespan(_app):
    with ExitStack() as models:
        model = None
        lock = Lock()

        def load():
            nonlocal model
            with lock:
                if model is None:
                    model = models.enter_context(open_zipformer(CHECKPOINT, threads=2))

        def decode(samples, hotwords=""):
            # Lock per window so a long upload does not stall a live session.
            load()
            with lock:
                return model(samples, hotwords=hotwords)

        yield {"load": load, "decode": decode}


def transcribe_upload(state, path, vocabulary):
    state.load()
    return transcribe_file(path, RUNS, model_id=str(CHECKPOINT), engine="zipformer",
                           threads=2, max_duration=300, vocabulary=vocabulary, decode=state.decode)


async def send_window(socket, pcm, offset):
    samples = np.frombuffer(pcm, dtype="<i2")
    if not np.any(samples):
        return
    result = await run_in_threadpool(
        recognize_window, socket.state.decode, samples.astype(np.float32) / 32768,
    )
    for start, end, text in result:
        await socket.send_json({
            "type": "segment", "text": text,
            "start": (offset + start) / SAMPLE_RATE,
            "end": (offset + end) / SAMPLE_RATE,
        })


def same_origin(connection):
    scheme = "https" if connection.url.scheme in {"https", "wss"} else "http"
    return connection.headers.get("origin") == f'{scheme}://{connection.headers.get("host")}'


async def transcribe_tab(socket: WebSocket):
    if not same_origin(socket):
        await socket.close(code=1008)
        return
    await socket.accept()
    pcm = bytearray()
    offset = quiet = 0
    try:
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                return
            if message.get("text") == "finish":
                break
            packet = message.get("bytes")
            if not packet or len(packet) > MAX_PACKET_BYTES or len(packet) % 2:
                await socket.close(code=1003, reason="Cần dữ liệu PCM 16 bit.")
                return

            remaining = 2 * (MAX_SESSION - offset) - len(pcm)
            packet = packet[:remaining]
            pcm.extend(packet)
            block = np.frombuffer(packet, dtype="<i2").astype(np.float32) / 32768
            quiet = quiet + len(block) if np.mean(block ** 2) < 0.005 ** 2 else 0
            buffered = len(pcm) // 2
            if buffered >= MAX_WINDOW or (buffered >= MIN_WINDOW and quiet >= QUIET_SAMPLES):
                cut = buffered
                if quiet < QUIET_SAMPLES:
                    # No pause arrived in time: cut at the quietest point and keep the rest.
                    samples = np.frombuffer(bytes(pcm), dtype="<i2").astype(np.float32) / 32768
                    cut = quietest_cut(samples, MIN_WINDOW, buffered)
                await send_window(socket, bytes(pcm[:2 * cut]), offset)
                offset += cut
                del pcm[:2 * cut]
                quiet = min(quiet, buffered - cut)
            if remaining == len(packet):
                break

        await send_window(socket, pcm, offset)
        await socket.send_json({
            "type": "done", "limit": offset + len(pcm) // 2 >= MAX_SESSION,
        })
        await socket.close()
    except WebSocketDisconnect:
        return
    except (ASRError, OSError, RuntimeError, ValueError):
        await socket.send_json({"type": "error", "message": "Zipformer gặp lỗi khi chép đoạn âm thanh."})
        await socket.close(code=1011)


async def redirect_live(_request):
    return RedirectResponse("/live/")


async def index(_request):
    return FileResponse(WEB / "index.html")


async def upload(request: Request):
    if not same_origin(request):
        return JSONResponse({"error": "Hãy tải tệp từ trang demo."}, status_code=403)
    suffix = request.headers.get("x-file-extension", "").lower()
    if suffix not in FORMATS:
        return JSONResponse({"error": "Hãy chọn tệp WAV, MP3 hoặc MP4."}, status_code=400)
    vocabulary = unquote(request.headers.get("x-vocabulary", ""))[:200]

    try:
        declared_size = int(request.headers.get("content-length", "0"))
        if declared_size > MAX_UPLOAD:
            return JSONResponse({"error": "Tệp vượt giới hạn 100 MiB."}, status_code=413)
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / ("upload" + suffix)
            received = 0
            with path.open("wb") as destination:
                async for chunk in request.stream():
                    received += len(chunk)
                    if received > MAX_UPLOAD:
                        return JSONResponse({"error": "Tệp vượt giới hạn 100 MiB."}, status_code=413)
                    destination.write(chunk)
            result, folder = await run_in_threadpool(transcribe_upload, request.state, path, vocabulary)
    except (ASRError, OSError, ValueError, ClientDisconnect) as exc:
        return JSONResponse({"error": str(exc) or "Không đọc được tệp tải lên."}, status_code=400)

    stats = result["audio"]
    return JSONResponse({
        "text": result["text"],
        "segments": result["segments"],
        "duration": result["duration_seconds"],
        "processing_seconds": result["timings"]["total_seconds"],
        "audio": {key: stats[key] for key in ("rms_dbfs", "peak_dbfs", "near_rail_percent", "digital_silence")},
        "audio_url": f"/api/audio/{folder.name}",
    })


async def normalized_audio(request: Request):
    run_id = request.path_params["run_id"]
    if re.fullmatch(r"\d{8}T\d{6}-[0-9a-f]{8}", run_id):
        path = RUNS / run_id / "normalized.wav"
        if path.is_file():
            return FileResponse(path, media_type="audio/wav")
    return JSONResponse({"error": "Không tìm thấy âm thanh đã xử lý."}, status_code=404)


app = Starlette(
    lifespan=lifespan,
    routes=[
        Route("/", index),
        Route("/live", redirect_live),
        Route("/live/", index),
        Route("/api/transcribe", upload, methods=["POST"]),
        Route("/api/audio/{run_id}", normalized_audio),
        WebSocketRoute("/live/ws", transcribe_tab),
        Mount("/live", app=StaticFiles(directory=WEB)),
    ],
)

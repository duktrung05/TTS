from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocket, WebSocketDisconnect
import numpy as np

from asr_engine.app.audio import SAMPLE_RATE
from asr_engine.app.errors import ASRError
from asr_engine.app.zipformer import quietest_cut, recognize_segments
from .common import same_origin
from backend.workers.live_meeting import LiveMeeting

MIN_WINDOW = 4 * SAMPLE_RATE
MAX_WINDOW = 6 * SAMPLE_RATE
QUIET_SAMPLES = 3 * SAMPLE_RATE // 10
MAX_PACKET_BYTES = 2 * SAMPLE_RATE // 4


async def send_window(socket, pcm, offset, recording, notify=True):
    samples = np.frombuffer(pcm, dtype="<i2")
    result = await run_in_threadpool(
        recognize_segments, socket.state.decode, samples.astype(np.float32) / 32768, offset,
    ) if np.any(samples) else []
    if recording:
        await run_in_threadpool(recording.append, pcm, result)
    if not notify:
        return
    for segment in result:
        await socket.send_json({"type": "segment", **segment})


async def stream(socket: WebSocket, max_session):
    if not same_origin(socket):
        await socket.close(code=1008)
        return
    await socket.accept()
    pcm = bytearray()
    offset = quiet = 0
    recording = LiveMeeting(socket.state.runs) if socket.query_params.get("save") == "1" else None
    if recording:
        socket.state.queue.live.add(recording.folder)
    try:
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                if pcm and recording:
                    await send_window(socket, pcm, offset, recording, notify=False)
                return
            if message.get("text") == "finish":
                break
            packet = message.get("bytes")
            if not packet or len(packet) > MAX_PACKET_BYTES or len(packet) % 2:
                await socket.close(code=1003, reason="Cần dữ liệu PCM 16 bit.")
                return

            remaining = 2 * (max_session - offset) - len(pcm)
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
                await send_window(socket, bytes(pcm[:2 * cut]), offset, recording)
                offset += cut
                del pcm[:2 * cut]
                quiet = min(quiet, buffered - cut)
            if remaining == len(packet):
                break

        await send_window(socket, pcm, offset, recording)
        saved = {}
        if recording:
            await run_in_threadpool(recording.close)
            socket.state.queue.live.discard(recording.folder)
            saved["meeting_id"] = recording.folder.name
            recording = None
        await socket.send_json({
            **saved, "type": "done", "limit": offset + len(pcm) // 2 >= max_session,
        })
        await socket.close()
    except WebSocketDisconnect:
        return
    except (ASRError, OSError, RuntimeError, ValueError):
        await socket.send_json({"type": "error", "message": "Zipformer gặp lỗi khi chép đoạn âm thanh."})
        await socket.close(code=1011)
    finally:
        if recording:
            try:
                await run_in_threadpool(recording.close)
            finally:
                socket.state.queue.live.discard(recording.folder)

"""Serve file uploads and live tab transcription on the same port."""

from contextlib import ExitStack, asynccontextmanager
from starlette.middleware import Middleware
from pathlib import Path
import re
from urllib.parse import unquote
from threading import Lock

from starlette.applications import Starlette
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles

from asr_engine.app.audio import SAMPLE_RATE
from backend.api.access import OwnerAccess
from backend.api import transcription as jobs
from backend.workers.long_audio import MAX_SECONDS
from asr_engine.app.zipformer import open_zipformer


from backend.api.meetings import meeting_routes
from backend.api.websocket import MAX_PACKET_BYTES, stream


ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / "models/ZipFormer-150M-CR-CTC-RNNT-6000h"
WEB = ROOT / "frontend/live"
RUNS = ROOT / "outputs/demo"
MAX_UPLOAD = 2 * 1024**3
MAX_SESSION = MAX_SECONDS * SAMPLE_RATE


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

        queue = jobs.Queue()
        try:
            yield {"decode": decode, "queue": queue, "runs": RUNS}
        finally:
            queue.pool.shutdown(wait=True, cancel_futures=True)


async def transcribe_tab(socket):
    await stream(socket, MAX_SESSION)


async def redirect_live(_request):
    return RedirectResponse("/live/")


async def index(_request):
    return FileResponse(WEB / "index.html")


def upload_title(request):
    name = " ".join(unquote(request.headers.get("x-file-name", "")).split())
    return Path(name).stem[:160].strip() or "Bản chép từ tệp"


async def upload(request):
    return await jobs.submit(request, upload_title(request), 0, MAX_UPLOAD)


async def create_meeting(request):
    title = request.query_params.get("title", "").strip()
    count = request.query_params.get("speakers", "0")
    if not 1 <= len(title) <= 160 or count not in {str(i) for i in range(9)}:
        return JSONResponse({"error": "Cần tên cuộc họp (1–160 ký tự) và số người nói từ 0–8."}, status_code=400)
    return await jobs.submit(request, title, int(count), MAX_UPLOAD)


async def normalized_audio(request: Request):
    run_id = request.path_params["run_id"]
    if re.fullmatch(r"\d{8}T\d{6}-[0-9a-f]{8}", run_id):
        path = RUNS / run_id / "normalized.wav"
        if path.is_file():
            return FileResponse(path, media_type="audio/wav")
    return JSONResponse({"error": "Không tìm thấy âm thanh đã xử lý."}, status_code=404)


class RevalidateFiles:
    """Make browsers check for updated pages, styles and scripts on every visit."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def send_fresh(message):
            if message["type"] == "http.response.start" and not scope["path"].startswith("/api/"):
                MutableHeaders(scope=message).setdefault("Cache-Control", "no-cache")
            await send(message)

        await self.app(scope, receive, send_fresh if scope["type"] == "http" else send)


app = Starlette(
    lifespan=lifespan,
    middleware=[Middleware(RevalidateFiles), Middleware(OwnerAccess)],
    routes=[
        *meeting_routes(ROOT, create_meeting),
        Route("/api/jobs", jobs.pending),
        Route("/api/jobs/{meeting_id}", jobs.job_status),
        Route("/api/jobs/{meeting_id}/resume", jobs.resume, methods=["POST"]),
        Route("/api/jobs/{meeting_id}/result", jobs.result),
        Route("/api/meetings/{meeting_id}", jobs.remove, methods=["DELETE"]),
        Route("/api/meetings/{meeting_id}/segments/{segment:int}", jobs.edit_segment, methods=["PATCH"]),
        Route("/", index),
        Route("/live", redirect_live),
        Route("/live/", index),
        Route("/api/transcribe", upload, methods=["POST"]),
        Route("/api/audio/{run_id}", normalized_audio),
        WebSocketRoute("/live/ws", transcribe_tab),
        Mount("/live", app=StaticFiles(directory=WEB)),
    ],
)

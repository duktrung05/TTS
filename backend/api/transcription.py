from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import re
import shutil
from uuid import uuid4
from urllib.parse import unquote

from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse

from backend.database import meetings
from backend.workers.live_meeting import finalize
from backend.workers.long_audio import read, run, write
from .common import error, fields, same_origin

RUN_ID = re.compile(r"\d{8}T\d{6}-[0-9a-f]{8}")


class Queue:
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="meeting")
        self.active = {}
        self.live = set()

    def start(self, folder, decode):
        future = self.active.get(folder)
        if not future or future.done():
            self.active = {p: f for p, f in self.active.items() if not f.done()}
            job = read(folder / "job.json")
            write(folder / "job.json", dict(job, status="queued", error=None))
            if job.get("kind") == "live":
                future = self.pool.submit(finalize, folder)
            else:
                future = self.pool.submit(run, folder, decode)
            self.active[folder] = future
        return future

    def busy(self, folder):
        return folder in self.live or (folder in self.active and not self.active[folder].done())


def location(request):
    key = request.path_params["meeting_id"]
    if RUN_ID.fullmatch(key):
        return request.state.runs / key


async def submit(request, title, speakers, limit):
    if not same_origin(request):
        return error("Yêu cầu phải đến từ trang ứng dụng.", 403)
    suffix = request.headers.get("x-file-extension", "").lower()
    if suffix not in {".mp3", ".wav", ".mp4"}:
        return error("Chọn WAV, MP3 hoặc MP4.", 400)
    key = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    folder = request.state.runs / key
    folder.mkdir(parents=True)
    source = folder / ("source" + suffix)
    try:
        size = 0
        with source.open("wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise OverflowError
                out.write(chunk)
        job = {"id": key, "title": title, "speakers": speakers, "vocabulary":
               unquote(request.headers.get("x-vocabulary", ""))[:200], "source": source.name,
               "status": "queued", "processed": 0, "duration": None}
        write(folder / "job.json", job)
    except (ClientDisconnect, OSError, OverflowError) as exc:
        shutil.rmtree(folder)
        return error("Không thể lưu tệp tải lên." if not isinstance(exc, OverflowError) else "Tệp quá lớn.",
                     413 if isinstance(exc, OverflowError) else 400)
    future = request.state.queue.start(folder, request.state.decode)
    if request.headers.get("prefer") == "respond-async":
        return JSONResponse(job, status_code=202)
    # Older HTTP clients expect the completed result in this response.
    import asyncio
    await asyncio.shield(asyncio.wrap_future(future))
    job = read(folder / "job.json")
    if job["status"] != "ready":
        return error(job["error"], 400)
    if request.url.path == "/api/meetings":
        return JSONResponse(await run_in_threadpool(meetings.get, key), status_code=201)
    return JSONResponse(upload_result(folder))


def upload_result(folder):
    r = read(folder / "transcript.json")
    meeting = meetings.get(folder.name)
    if meeting:
        r["segments"] = meeting["segments"]
    if "audio" not in r:
        return meeting
    return {"meeting_id": folder.name, "segments": r["segments"], "text": r["text"], "audio": r["audio"],
            "duration": r["duration_seconds"], "processing_seconds": r["timings"]["total_seconds"],
            "audio_url": f"/api/audio/{folder.name}"}


async def job_status(request):
    folder = location(request)
    if not folder or not (folder / "job.json").is_file():
        return error("Không tìm thấy tác vụ.", 404)
    job = read(folder / "job.json")
    if job["status"] in {"queued", "processing", "recording"} and not request.state.queue.busy(folder):
        job["status"] = "interrupted"
    return JSONResponse(job)


async def resume(request):
    if not same_origin(request):
        return error("Sai nguồn yêu cầu.", 403)
    folder = location(request)
    if not folder or not (folder / "job.json").is_file():
        return error("Không tìm thấy tác vụ.", 404)
    if not request.state.queue.busy(folder) and read(folder / "job.json")["status"] != "ready":
        request.state.queue.start(folder, request.state.decode)
    return JSONResponse({"id": folder.name}, status_code=202)


async def pending(request):
    result = []
    for manifest in sorted(request.state.runs.glob("*/job.json"), reverse=True):
        job = read(manifest)
        if job["status"] != "ready":
            if not request.state.queue.busy(manifest.parent) and job["status"] != "failed":
                job["status"] = "interrupted"
            result.append(job)
    return JSONResponse(result)


async def result(request):
    folder = location(request)
    if not folder or not (folder / "job.json").is_file() or read(folder / "job.json")["status"] != "ready":
        return error("Chưa có bản chép hoàn tất.", 404)
    return JSONResponse(upload_result(folder))


async def remove(request):
    if not same_origin(request):
        return error("Sai nguồn yêu cầu.", 403)
    folder = location(request)
    if not folder or not (folder.is_dir() or meetings.get(folder.name)):
        return error("Không tìm thấy bản ghi.", 404)
    if request.state.queue.busy(folder):
        return error("Chờ tác vụ hoàn tất trước khi xóa.", 409)
    # Deleting files first keeps the row available for retry after an I/O failure.
    if folder.exists():
        shutil.rmtree(folder)
    meetings.delete(folder.name)
    return JSONResponse({"deleted": True})


async def edit_segment(request):
    changes, invalid = await fields(request)
    if invalid:
        return invalid
    allowed = {"edited_text": str, "speaker_id": str, "speaker_name": str, "is_bookmarked": bool}
    if not changes or any(k not in allowed or type(v) is not allowed[k] or
                          (isinstance(v, str) and len(v) > (4000 if k == "edited_text" else 120))
                          for k, v in changes.items()):
        return error("Trường chỉnh sửa không hợp lệ.", 400)
    ok = await run_in_threadpool(meetings.edit, request.path_params["meeting_id"], request.path_params["segment"], changes)
    return JSONResponse({"saved": True}) if ok else error("Không tìm thấy đoạn.", 404)

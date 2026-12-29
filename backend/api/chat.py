from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from backend.database.meetings import get
from backend.services.rag import answer
from .common import fields, error


async def chat(request):
    data, invalid = await fields(request)
    if invalid:
        return invalid
    q = data.get("question")
    if not isinstance(q, str) or not 1 <= len(q.strip()) <= 500:
        return error("Nhập câu hỏi từ 1–500 ký tự.", 400)
    meeting = await run_in_threadpool(get, request.path_params["meeting_id"])
    if meeting is None:
        return error("Không tìm thấy cuộc họp.", 404)
    return JSONResponse(answer(q, meeting["segments"]))

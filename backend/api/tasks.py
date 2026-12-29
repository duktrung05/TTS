from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from backend.database.meetings import set_done
from .common import fields, error


async def update_task(request):
    data, invalid = await fields(request)
    if invalid:
        return invalid
    if not isinstance(data.get("done"), bool):
        return error("Trạng thái phải là true hoặc false.", 400)
    updated = await run_in_threadpool(set_done, request.path_params["meeting_id"],
                                      request.path_params["segment"], data["done"])
    return JSONResponse({"done": data["done"]}) if updated else error("Không tìm thấy đầu việc.", 404)

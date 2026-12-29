from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from backend.database.meetings import get, listing
from .chat import chat
from .common import error
from .tasks import update_task


async def index(request):
    return JSONResponse(await run_in_threadpool(listing))


async def detail(request):
    meeting = await run_in_threadpool(get, request.path_params["meeting_id"])
    return JSONResponse(meeting) if meeting else error("Không tìm thấy cuộc họp.", 404)


def meeting_routes(root, create):
    def page(request):
        return FileResponse(root / "frontend/pages/meetings.html")

    base = "/api/meetings"
    return [
        Route("/meetings/", page),
        Mount("/components", StaticFiles(directory=root / "frontend/components")),
        Mount("/services", StaticFiles(directory=root / "frontend/services")),
        Route(base, index), Route(base, create, methods=["POST"]),
        Route(base + "/{meeting_id}", detail),
        Route(base + "/{meeting_id}/tasks/{segment:int}", update_task, methods=["PATCH"]),
        Route(base + "/{meeting_id}/chat", chat, methods=["POST"]),
    ]

import json

from starlette.responses import JSONResponse


def same_origin(connection):
    scheme = "https" if connection.url.scheme in {"https", "wss"} else "http"
    return connection.headers.get("origin") == f'{scheme}://{connection.headers.get("host")}'


def error(message, status):
    return JSONResponse({"error": message}, status_code=status)


async def fields(request):
    if not same_origin(request):
        return {}, error("Yêu cầu phải đến từ trang cuộc họp.", 403)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 8192:
            return {}, error("Nội dung quá dài.", 413)
        body.extend(chunk)
    try:
        value = json.loads(body)
    except (ValueError, UnicodeError):
        value = None
    if not isinstance(value, dict):
        return {}, error("Cần một đối tượng JSON.", 400)
    return value, None

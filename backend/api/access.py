"""Single-owner HTTP Basic access for the local meeting workspace."""
import base64
import binascii
import os
from secrets import compare_digest, token_urlsafe
from functools import lru_cache

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from backend.database import meetings


@lru_cache(maxsize=1)
def local_password():
    meetings.STORAGE.mkdir(parents=True, exist_ok=True)
    key = meetings.STORAGE / ".access-key"
    try:
        fd = os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w") as stream:
            stream.write(token_urlsafe(32))
    secret = key.read_text().strip()
    if not secret:
        raise RuntimeError("Khóa truy cập trống.")
    return secret


class OwnerAccess:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        auth = Headers(scope=scope).get("authorization", "").split()
        credentials = b""
        if len(auth) == 2 and auth[0].lower() == "basic":
            try:
                credentials = base64.b64decode(auth[1], validate=True)
            except (ValueError, binascii.Error):
                pass
        password = os.getenv("MEETING_PASSWORD") or local_password()
        if compare_digest(credentials, ("meeting:" + password).encode()):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        response = PlainTextResponse("Đăng nhập bằng tài khoản meeting.", status_code=401,
                                     headers={"WWW-Authenticate": 'Basic realm="Meetings", charset="UTF-8"',
                                              "Cache-Control": "no-store"})
        await response(scope, receive, send)

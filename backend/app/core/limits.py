"""Refuse requests that are larger than anything the app expects, before they are read."""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class _TooLarge(Exception):
    pass


class BodyLimit:
    def __init__(self, app: ASGIApp, most: int) -> None:
        self.app, self.most = app, most

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        stated = dict(scope["headers"]).get(b"content-length", b"")
        if stated.isdigit() and int(stated) > self.most:
            await self._refuse(scope, receive, send)
            return
        read, started = 0, False

        async def counted() -> Message:  # the stated length can be missing
            nonlocal read
            message = await receive()
            read += len(message.get("body", b""))
            if read > self.most:
                raise _TooLarge
            return message

        async def watched(message: Message) -> None:
            nonlocal started
            if read > self.most and not started:
                return  # the app calls it an unreadable body, but it is a large one
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, counted, watched)
        except _TooLarge:
            pass
        if read > self.most and not started:
            await self._refuse(scope, receive, send)

    async def _refuse(self, scope: Scope, receive: Receive, send: Send) -> None:
        detail = {"code": "too_large", "message": "This is too large to upload."}
        response = JSONResponse({"detail": detail}, 413, {"Connection": "close"})
        await response(scope, receive, send)

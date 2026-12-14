"""Request-level protections that apply to every route."""

import logging
import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("app.access")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "cloudguard"
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; sandbox",
}


class _BodyTooLarge(Exception):
    pass


class ProtectionMiddleware:
    """CSRF header check, body size limit, security headers and an access log.

    The custom header cannot be sent cross-origin without a CORS preflight,
    and this API never answers one. It backs up the SameSite=Strict cookie.
    """

    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self._app, self._limit = app, max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started, status_code, response_started, received = time.monotonic(), 500, False, 0
        too_large = False
        path, headers = scope["path"], Headers(scope=scope)

        async def limited_receive() -> Message:
            nonlocal received, too_large
            message = await receive()
            received += len(message.get("body", b""))
            if received > self._limit:
                too_large = True
                raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                status_code, response_started = message["status"], True
                response_headers = MutableHeaders(scope=message)
                for name, value in _SECURITY_HEADERS.items():
                    # The interactive docs need scripts; they are disabled in production.
                    if name != "Content-Security-Policy" or not path.startswith("/api/docs"):
                        response_headers[name] = value
            await send(message)

        async def app_send(message: Message) -> None:
            # FastAPI reports the aborted body as a parse error; that answer is replaced below.
            if not too_large or response_started:
                await guarded_send(message)

        async def refuse(code: int, detail: str) -> None:
            await JSONResponse({"detail": detail}, code)(scope, receive, guarded_send)

        length = headers.get("content-length", "0")
        try:
            if scope["method"] not in SAFE_METHODS and headers.get(CSRF_HEADER) != CSRF_VALUE:
                await refuse(403, "The request is missing the X-Requested-With header.")
            elif not length.isdigit() or int(length) > self._limit:
                await refuse(413, "The request is larger than the allowed size.")
            else:
                await self._app(scope, limited_receive, app_send)
        except _BodyTooLarge:
            pass
        finally:
            if too_large and not response_started:
                await refuse(413, "The request is larger than the allowed size.")
            if path != "/api/v1/health":
                logger.info(
                    "%s %s %s", scope["method"], path, status_code,
                    extra={"event": "http_request", "duration_ms": round((time.monotonic() - started) * 1000)},
                )  # fmt: skip

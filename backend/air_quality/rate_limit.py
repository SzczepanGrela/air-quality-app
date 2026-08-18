import asyncio
import time
from collections import defaultdict, deque

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class RateLimitMiddleware:
    """Per-process limiter; Cloudflare and NPM provide distributed outer layers."""

    def __init__(self, app: ASGIApp, requests_per_minute: int = 120) -> None:
        self.app = app
        self.limit = requests_per_minute
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = asyncio.Lock()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path", "").startswith("/api/v1/health"):
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        key = client[0] if client else "unknown"
        now = time.monotonic()
        async with self.lock:
            queue = self.hits[key]
            while queue and queue[0] <= now - 60:
                queue.popleft()
            allowed = len(queue) < self.limit
            if allowed:
                queue.append(now)
        if not allowed:
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [(b"content-type", b"application/json"), (b"retry-after", b"60")],
                }
            )
            await send({"type": "http.response.body", "body": b'{"detail":"Rate limit exceeded"}'})
            return

        async def add_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).append("X-RateLimit-Limit", str(self.limit))
            await send(message)

        await self.app(scope, receive, add_headers)


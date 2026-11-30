"""Простой in-memory token bucket по IP. Приложение однопользовательское и работает в одном процессе,
поэтому Redis не нужен. За Caddy IP берётся из X-Forwarded-For (Caddy его перезаписывает)."""
import time
from collections import OrderedDict
from threading import Lock

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


class RateLimiter:
    def __init__(self, per_minute: int, max_keys: int = 10_000):
        self.rate = per_minute / 60.0
        self.capacity = float(per_minute)
        self.buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()
        self.lock = Lock()
        self.max_keys = max_keys

    def allow(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self.lock:
            tokens, ts = self.buckets.pop(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - ts) * self.rate)
            ok = tokens >= 1
            self.buckets[key] = (tokens - 1 if ok else tokens, now)
            while len(self.buckets) > self.max_keys:
                self.buckets.popitem(last=False)
            return ok


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, per_minute: int):
        super().__init__(app)
        self.limiter = RateLimiter(per_minute)

    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith(("/api/", "/telegram/")):
            fwd = request.headers.get("x-forwarded-for")
            ip = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "?")
            if not self.limiter.allow(ip):
                return JSONResponse({"error": "rate_limited", "detail": "Слишком много запросов"}, status_code=429)
        return await call_next(request)

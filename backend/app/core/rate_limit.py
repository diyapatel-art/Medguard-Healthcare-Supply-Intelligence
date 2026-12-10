"""In-memory sliding-window rate limiter middleware for auth and API endpoints."""

from collections import defaultdict, deque
import time
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Simple bounded sliding-window per-IP rate limiter protecting auth and API endpoints."""

    MAX_BUCKETS = 5000

    def __init__(self, app):
        super().__init__(app)
        self._buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def reset(self) -> None:
        self._buckets.clear()

    @staticmethod
    def _extract_client_ip(request: Request) -> str:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            first_ip = forwarded_for.split(",")[0].strip()
            if first_ip:
                return first_ip
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
        return request.client.host if request.client else "unknown"

    def _evict_stale_buckets(self, window_start: float) -> None:
        stale_keys = [
            key
            for key, dq in self._buckets.items()
            if not dq or dq[-1] < window_start
        ]
        for key in stale_keys:
            self._buckets.pop(key, None)
        while len(self._buckets) >= self.MAX_BUCKETS:
            oldest_key = next(iter(self._buckets))
            self._buckets.pop(oldest_key, None)

    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_settings()
        if not settings.rate_limit_enabled or request.url.path == "/health":
            return await call_next(request)

        client_ip = self._extract_client_ip(request)
        is_auth = request.url.path == "/api/v1/auth/login"
        bucket_type = "auth" if is_auth else "api"
        limit = settings.auth_rate_limit_per_min if is_auth else settings.api_rate_limit_per_min

        now = time.monotonic()
        window_start = now - 60.0
        key = (client_ip, bucket_type)
        if key not in self._buckets and len(self._buckets) >= self.MAX_BUCKETS:
            self._evict_stale_buckets(window_start)
        bucket = self._buckets[key]

        while bucket and bucket[0] < window_start:
            bucket.popleft()

        if len(bucket) >= limit:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Rate limit exceeded. Please wait before retrying.",
                    "bucket": bucket_type,
                },
            )

        bucket.append(now)
        return await call_next(request)

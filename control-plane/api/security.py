import hmac
import os
import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse


class ApiSecurity:
    def __init__(self) -> None:
        self.api_key = os.getenv("CLOUDSENTINEL_API_KEY")
        self.rate_limit = int(os.getenv("CLOUDSENTINEL_RATE_LIMIT", "120"))
        self.rate_window = int(os.getenv("CLOUDSENTINEL_RATE_WINDOW_SECONDS", "60"))
        self.requests: dict[str, deque[float]] = defaultdict(deque)

    async def middleware(self, request: Request, call_next):
        if request.url.path not in ("/health", "/metrics", "/openapi.json", "/docs", "/redoc"):
            if self.api_key:
                supplied = request.headers.get("x-api-key", "")
                if not hmac.compare_digest(supplied, self.api_key):
                    return JSONResponse(status_code=401, content={"detail": "invalid or missing API key"})

            identity = request.headers.get("x-forwarded-for", request.client.host if request.client else "unknown")
            now = time.monotonic()
            bucket = self.requests[identity]
            while bucket and now - bucket[0] > self.rate_window:
                bucket.popleft()
            if len(bucket) >= self.rate_limit:
                return JSONResponse(status_code=429, content={"detail": "rate limit exceeded"})
            bucket.append(now)

        return await call_next(request)

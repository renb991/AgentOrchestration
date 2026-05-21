"""API middleware components."""

import time
import logging
from typing import Callable, Optional
from urllib.parse import urlparse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger(__name__)


def _normalize_path(path: str) -> str:
    """Normalize a URL path for consistent security checks.

    - Strips trailing slashes (except root "/")
    - Collapses consecutive slashes
    - Resolves "." and ".." segments
    - Lowercases for case-insensitive matching
    """
    if not path:
        return "/"

    # Lowercase for case-insensitive matching
    path = path.lower()

    # Collapse consecutive slashes
    while "//" in path:
        path = path.replace("//", "/")

    # Strip trailing slash (but keep root "/")
    if path != "/" and path.endswith("/"):
        path = path[:-1]

    # Resolve . and .. segments
    parts = []
    for segment in path.split("/"):
        if segment == ".":
            continue
        elif segment == "..":
            if parts and parts[-1] != "":
                parts.pop()
        else:
            parts.append(segment)

    normalized = "/".join(parts)
    if not normalized:
        return "/"

    # Ensure it starts with /
    if not normalized.startswith("/"):
        normalized = "/" + normalized

    return normalized


# Paths that are exempt from authentication
PUBLIC_PATHS = frozenset({
    "/api/v2/auth/token",
    "/api/docs",
    "/api/redoc",
    "/health",
})


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        normalized_path = _normalize_path(request.url.path)

        # Check if this is a protected path
        if normalized_path.startswith("/api/v2") and normalized_path not in PUBLIC_PATHS:
            token = request.headers.get("Authorization", "")
            if not token.startswith("Bearer "):
                # Log the attempt without exposing sensitive data
                logger.warning(
                    "Auth rejected: method=%s path=%s reason=missing_bearer_token",
                    request.method,
                    normalized_path,
                )
                return Response(status_code=401, content="Unauthorized")

        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, max_requests: int = 100, window: int = 60):
        super().__init__(app)
        self.max_requests = max_requests
        self.window = window
        self._requests = {}

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        client_ip = request.client.host if request.client else "unknown"
        now = time.time()

        if client_ip not in self._requests:
            self._requests[client_ip] = []

        self._requests[client_ip] = [t for t in self._requests[client_ip] if now - t < self.window]

        if len(self._requests[client_ip]) >= self.max_requests:
            return Response(status_code=429, content="Too many requests")

        self._requests[client_ip].append(now)
        return await call_next(request)


class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        start = time.time()
        response = await call_next(request)
        duration = time.time() - start
        logger.info(f"{request.method} {request.url.path} {response.status_code} {duration:.3f}s")
        return response

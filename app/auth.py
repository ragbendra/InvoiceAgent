"""Optional password for public demos: set DEMO_PASSWORD to require HTTP Basic auth."""

import base64
import secrets

from fastapi import Request, Response

from app.config import settings


async def require_demo_password(request: Request, call_next):
    password = settings.demo_password
    if not password or request.url.path == "/health":
        return await call_next(request)

    header = request.headers.get("authorization", "")
    expected = "Basic " + base64.b64encode(f"demo:{password}".encode()).decode()
    if secrets.compare_digest(header.encode(), expected.encode()):
        return await call_next(request)
    return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="demo"'})

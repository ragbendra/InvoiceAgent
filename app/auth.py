"""Optional demo sign-in: set DEMO_PASSWORD to require a signed session cookie."""

import hashlib
import hmac
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from app.config import settings


COOKIE = "desk_session"
SESSION_SECONDS = 12 * 60 * 60
USERNAME = "demo"
# Reachable without a session: the sign-in page, its assets and the health check.
PUBLIC_PATHS = {"/health", "/login", "/static/login.js", "/static/motion.css"}

router = APIRouter(prefix="/auth", tags=["auth"])


class Credentials(BaseModel):
    username: str
    password: str


def _sign(expires: str) -> str:
    key = (settings.demo_password or "").encode()
    return hmac.new(key, expires.encode(), hashlib.sha256).hexdigest()


def has_session(request: Request) -> bool:
    expires, _, signature = request.cookies.get(COOKIE, "").partition(".")
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return secrets.compare_digest(signature.encode(), _sign(expires).encode())


def _start_session(request: Request, response: Response) -> None:
    expires = str(int(time.time()) + SESSION_SECONDS)
    # Hosts such as Render terminate TLS and forward the original scheme.
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    response.set_cookie(
        COOKIE,
        f"{expires}.{_sign(expires)}",
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=scheme == "https",
    )


@router.post("/demo", status_code=204)
async def enter_demo(request: Request, response: Response) -> None:
    """One-click entry for visitors. It does not protect data from anyone with the link."""

    _start_session(request, response)


@router.post("/login", status_code=204)
async def login(credentials: Credentials, request: Request, response: Response) -> None:
    password = settings.demo_password or ""
    valid = secrets.compare_digest(credentials.username.encode(), USERNAME.encode())
    valid &= secrets.compare_digest(credentials.password.encode(), password.encode())
    if password and not valid:
        raise HTTPException(status_code=401, detail="incorrect username or password")
    _start_session(request, response)


@router.post("/logout", status_code=204)
async def logout(response: Response) -> None:
    response.delete_cookie(COOKIE)


@router.get("/status")
async def auth_status() -> dict[str, bool]:
    return {"enabled": bool(settings.demo_password)}


async def require_session(request: Request, call_next):
    path = request.url.path
    public = path in PUBLIC_PATHS or path.startswith("/auth/")
    if not settings.demo_password or public or has_session(request):
        return await call_next(request)
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        return RedirectResponse("/login", status_code=303)
    return JSONResponse({"detail": "sign in required"}, status_code=401)

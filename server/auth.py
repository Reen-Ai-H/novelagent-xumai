"""可选账户模式：密码派生、哈希会话、同源校验及单进程限流。"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from collections import deque
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from . import schemas as S
from .demo import seed_demo

COOKIE = "xumai_session"
TTL = 30 * 24 * 60 * 60
router = APIRouter(prefix="/api/auth")


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
    return salt.hex() + ":" + digest.hex()


def verify_password(password: str, encoded: str) -> bool:
    salt, _ = encoded.split(":", 1)
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt)), encoded)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class RateLimiter:
    """IP 和邮箱分别计数，避免换邮箱绕过 IP 或换 IP 绕过邮箱。"""

    def __init__(self, limit: int = 10, window: int = 600):
        self.limit, self.window = limit, window
        self.entries: dict[str, deque[float]] = {}
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        current = time.monotonic()
        with self.lock:
            stale = [k for k, q in self.entries.items() if q[-1] <= current - self.window]
            for k in stale:
                del self.entries[k]
            if key not in self.entries and len(self.entries) >= 10000:
                return False
            queue = self.entries.setdefault(key, deque())
            while queue and queue[0] <= current - self.window:
                queue.popleft()
            if len(queue) >= self.limit:
                return False
            queue.append(current)
            return True


def _origin(value: str) -> tuple[str, str, int] | None:
    try:
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
            return None
        return url.scheme, url.hostname.lower(), url.port or (443 if url.scheme == "https" else 80)
    except ValueError:
        return None


async def protect_request(request: Request, call_next):
    if request.app.state.settings.auth_mode == "accounts" and request.url.path.startswith("/api/"):
        if request.method in ("POST", "PATCH", "DELETE", "PUT"):
            source = request.headers.get("origin")
            if source is None:
                source = request.headers.get("referer", "")
            origin = _origin(source)
            if origin is None or origin != _origin(str(request.url)):
                return JSONResponse(status_code=403, content={"detail": "请求来源不受信任，请从本站重试。"})
        if request.method == "POST" and request.url.path.rstrip("/") in ("/api/auth/login", "/api/auth/register"):
            # Do not trust X-Forwarded-For supplied by a client.
            ip = request.client.host if request.client else "unknown"
            if not request.app.state.auth_limiter.allow("ip:" + ip):
                return JSONResponse(status_code=429, content={"detail": "尝试过于频繁，请稍后再试。"},
                                    headers={"Retry-After": "600"})
    return await call_next(request)


def _set_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=TTL, httponly=True,
                        secure=request.app.state.settings.cookie_secure, samesite="lax", path="/")


def session_user(request: Request, response: Response) -> S.User:
    if request.app.state.settings.auth_mode == "local":
        return S.User(id="local", email="")
    token = request.cookies.get(COOKIE, "")
    user = request.app.state.store.resolve_session(token_hash(token), int(time.time()), TTL) if token else None
    if user is None:
        raise HTTPException(401, "请先登录。")
    _set_cookie(request, response, token)
    return user


def current_user(user: S.User = Depends(session_user)) -> str:
    return user.id


def accounts_only(request: Request) -> None:
    if request.app.state.settings.auth_mode != "accounts":
        raise HTTPException(404, "本地模式无需登录。")


def _check_email_limit(request: Request, email: str) -> None:
    if not request.app.state.auth_limiter.allow("email:" + email):
        raise HTTPException(429, "尝试过于频繁，请稍后再试。", headers={"Retry-After": "600"})


def _login(request: Request, response: Response, user: S.User) -> S.User:
    store = request.app.state.store
    previous = request.cookies.get(COOKIE)
    if previous:
        store.delete_session(token_hash(previous))
    token = secrets.token_urlsafe(32)
    store.create_session(token_hash(token), user.id, int(time.time()), TTL)
    _set_cookie(request, response, token)
    return user


@router.post("/register", response_model=S.User, status_code=201, dependencies=[Depends(accounts_only)])
def register(credentials: S.AuthCredentials, request: Request, response: Response) -> S.User:
    _check_email_limit(request, credentials.email)
    store = request.app.state.store
    try:
        user = store.create_user(credentials.email, hash_password(credentials.password))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "无法注册，请检查邮箱或尝试登录。") from None
    if request.app.state.settings.seed_demo:
        seed_demo(store, user.id)
    return _login(request, response, user)


@router.post("/login", response_model=S.User, dependencies=[Depends(accounts_only)])
def login(credentials: S.AuthCredentials, request: Request, response: Response) -> S.User:
    _check_email_limit(request, credentials.email)
    row = request.app.state.store.user_credentials(credentials.email)
    # Unknown users still perform the same expensive password derivation.
    encoded = row["password_hash"] if row else "00" * 16 + ":" + "00" * 32
    valid = verify_password(credentials.password, encoded)
    if row is None or not valid:
        raise HTTPException(401, "邮箱或密码不正确。")
    return _login(request, response, S.User.model_validate(row))


@router.post("/logout", status_code=204, dependencies=[Depends(accounts_only)])
def logout(request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        request.app.state.store.delete_session(token_hash(token))
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax",
                           secure=request.app.state.settings.cookie_secure)


@router.get("/me", response_model=S.User)
def me(user: S.User = Depends(session_user)) -> S.User:
    return user

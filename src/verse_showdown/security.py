from hashlib import sha256
from secrets import token_urlsafe
from time import time
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response
from redis.exceptions import RedisError
from sqlalchemy import delete
from sqlmodel import Session

from .models import Account, LoginSession

SESSION_AGE = 60 * 60 * 12
HASHER = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)
DUMMY_HASH = HASHER.hash(token_urlsafe())
RATE_WINDOW = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {count, redis.call('TTL', KEYS[1])}
"""


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def check_password(encoded: str, password: str) -> bool:
    try:
        return HASHER.verify(encoded, password)
    except InvalidHashError, VerificationError:
        return False


def database(request: Request):
    with Session(request.app.state.database) as session:
        yield session


Db = Annotated[Session, Depends(database)]


def session_cookie(request: Request) -> str:
    return "__Host-vs_session" if request.app.state.settings.secure_cookies else "vs_session"


def current_account(request: Request, db: Db) -> Account:
    token = request.cookies.get(session_cookie(request), "")
    login = db.get(LoginSession, digest(token)) if 0 < len(token) <= 128 else None
    if login is None or login.expires_at <= int(time()):
        raise HTTPException(401, "Sign in to continue.")
    account = db.get(Account, login.account_id)
    if account is None:
        raise HTTPException(401, "Sign in to continue.")
    return account


Player = Annotated[Account, Depends(current_account)]


def revoke_session(request: Request, db: Session) -> None:
    token = request.cookies.get(session_cookie(request), "")
    if 0 < len(token) <= 128:
        db.exec(delete(LoginSession).where(LoginSession.digest == digest(token)))


def issue_session(request: Request, response: Response, db: Session, account: Account) -> None:
    revoke_session(request, db)
    now = int(time())
    db.exec(delete(LoginSession).where(LoginSession.expires_at <= now))
    token = token_urlsafe(32)
    db.add(LoginSession(digest=digest(token), account_id=account.id, expires_at=now + SESSION_AGE))
    db.commit()
    response.set_cookie(
        session_cookie(request),
        token,
        max_age=SESSION_AGE,
        httponly=True,
        secure=request.app.state.settings.secure_cookies,
        samesite="lax",
    )


def rate_limit(request: Request, group: str, key: str, limit: int, seconds: int) -> None:
    try:
        count, ttl = request.app.state.redis.eval(
            RATE_WINDOW, 1, f"verse-showdown:rate:{group}:{digest(key)}", seconds
        )
    except RedisError:
        raise HTTPException(503, "Service temporarily unavailable.") from None
    if count > limit:
        raise HTTPException(429, "Too many requests.", headers={"Retry-After": str(max(1, ttl))})


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def limit_api(request: Request) -> None:
    rate_limit(request, "api", client_key(request), 180, 60)


def limit_auth(request: Request) -> None:
    rate_limit(request, "auth", client_key(request), 25, 60)

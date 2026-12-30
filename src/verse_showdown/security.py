from hashlib import sha256
from secrets import token_urlsafe
from threading import BoundedSemaphore
from time import time
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response
from redis.exceptions import RedisError
from sqlalchemy import delete
from sqlmodel import Session, select

from .models import Account, LoginSession

SESSION_AGE = 60 * 60 * 24 * 30
RECENT_SESSION_AGE = 60 * 15
HASHER = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)
DUMMY_HASH = HASHER.hash(token_urlsafe())
# Each hash holds 64 MiB while it runs. Two at a time keeps a crowd signing in at once within a
# small server's memory. The rest wait their turn for a few milliseconds each.
HASH_SLOTS = BoundedSemaphore(2)
RATE_WINDOW = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {count, redis.call('TTL', KEYS[1])}
"""


def digest(value: str) -> str:
    """Hash a string for storage or key derivation.

    Args:
        value: UTF-8 string to hash.

    Returns:
        The hexadecimal SHA-256 digest.
    """
    return sha256(value.encode()).hexdigest()


def hash_password(password: str) -> str:
    """Hash a password once a hashing slot is free.

    Args:
        password: Password submitted by the player.

    Returns:
        The encoded Argon2 hash to store.
    """
    with HASH_SLOTS:
        return HASHER.hash(password)


def check_password(encoded: str, password: str) -> bool:
    """Verify a password against a stored Argon2 hash once a hashing slot is free.

    Args:
        encoded: Encoded Argon2 hash read from storage.
        password: Password submitted by the player.

    Returns:
        True when the password matches, or False for a mismatch or invalid hash.
    """
    try:
        with HASH_SLOTS:
            return HASHER.verify(encoded, password)
    except InvalidHashError, VerificationError:
        return False


def database(request: Request):
    """Supply a database session for one request.

    Args:
        request: Request with access to the application's database engine.

    Yields:
        A SQLModel session closed when the request dependency exits.
    """
    with Session(request.app.state.database) as session:
        yield session


Db = Annotated[Session, Depends(database)]


def session_cookie(request: Request) -> str:
    """Select the session cookie name for the configured origin.

    Args:
        request: Request with access to cookie settings.

    Returns:
        The HTTPS host-prefixed name or the loopback development name.
    """
    return "__Host-vs_session" if request.app.state.settings.secure_cookies else "vs_session"


def session_digest(request: Request) -> str | None:
    token = request.cookies.get(session_cookie(request), "")
    return digest(token) if 0 < len(token) <= 128 else None


def current_account(request: Request, db: Db) -> Account:
    """Resolve the player from a valid session cookie.

    Args:
        request: Incoming request carrying the session cookie.
        db: Request-scoped database session.

    Returns:
        The account that owns the session.

    Raises:
        HTTPException: If the session is missing, expired, or has no matching account.
    """
    key = session_digest(request)
    if key is None:
        raise HTTPException(401, "Sign in to continue.")
    query = (
        select(Account)
        .join(LoginSession, LoginSession.account_id == Account.id)
        .where(LoginSession.digest == key, LoginSession.expires_at > int(time()), ~Account.blocked)
    )
    writes = request.method not in {"GET", "HEAD", "OPTIONS"}
    if writes:
        # Serialize protected writes with account removal and changes to access.
        query = query.with_for_update(of=Account)
    account = db.exec(query).one_or_none()
    if account is None:
        raise HTTPException(401, "Sign in to continue.")
    if writes:
        # A revocation may have committed while the query waited for the account row.
        login = db.get(LoginSession, key)
        if login is None or login.expires_at <= int(time()):
            raise HTTPException(401, "Sign in to continue.")
    return account


Player = Annotated[Account, Depends(current_account)]


def revoke_session(request: Request, db: Session) -> None:
    """Mark the submitted session for deletion.

    Args:
        request: Incoming request carrying the token to revoke.
        db: Database session whose caller commits the deletion.
    """
    key = session_digest(request)
    if key is not None:
        db.exec(delete(LoginSession).where(LoginSession.digest == key))


def clear_session_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(
        session_cookie(request),
        httponly=True,
        secure=request.app.state.settings.secure_cookies,
        samesite="lax",
    )


def require_recent_session(request: Request, db: Session) -> None:
    key = session_digest(request)
    login = db.get(LoginSession, key) if key is not None else None
    if login is None or login.expires_at - SESSION_AGE + RECENT_SESSION_AGE <= int(time()):
        raise HTTPException(403, "Sign out and sign back in before deleting your profile.")


def issue_session(request: Request, response: Response, db: Session, account: Account) -> None:
    """Replace the caller's session with a new opaque token.

    Args:
        request: Incoming request that may carry a session to replace.
        response: Response to receive the new cookie.
        db: Database session in which to commit the session change.
        account: Account that will own the new session.
    """
    if account.blocked:
        raise HTTPException(403, "This account is blocked.")
    revoke_session(request, db)
    now = int(time())
    expired = select(LoginSession.digest).where(LoginSession.expires_at <= now)
    db.exec(
        delete(LoginSession).where(
            LoginSession.digest.in_(expired.with_for_update(skip_locked=True))
        )
    )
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
    """Count a request against a fixed Redis window.

    Args:
        request: Request with access to the Redis client.
        group: Namespace for the request budget.
        key: Identity whose requests share the budget.
        limit: Maximum allowed requests per window.
        seconds: Window duration in seconds.

    Raises:
        HTTPException: If the budget is exceeded or Redis is unavailable.
    """
    try:
        count, ttl = request.app.state.redis.eval(
            RATE_WINDOW, 1, f"verse-showdown:rate:{group}:{digest(key)}", seconds
        )
    except RedisError:
        raise HTTPException(503, "Service temporarily unavailable.") from None
    if count > limit:
        raise HTTPException(429, "Too many requests.", headers={"Retry-After": str(max(1, ttl))})


def client_key(request: Request) -> str:
    """Identify the caller for per-client request limits.

    Args:
        request: Incoming request with a peer address.

    Returns:
        The client host, or a shared fallback when no address is available.
    """
    return request.client.host if request.client else "unknown"


def limit_api(request: Request) -> None:
    """Enforce the per-client API request budget.

    A client is an address, and a whole group on one Wi-Fi network shares it.

    Args:
        request: Incoming API request.

    Raises:
        HTTPException: If the request is rate-limited or Redis is unavailable.
    """
    key = client_key(request)
    if request.method == "GET" and request.url.path.rpartition("/")[0].endswith("/quote/rooms"):
        rate_limit(request, "quote-state-ip", key, 900, 60)
    else:
        rate_limit(request, "api", key, 1200, 60)


def limit_auth(request: Request) -> None:
    """Enforce the tighter per-client sign-in request budget.

    Args:
        request: Incoming authentication request.

    Raises:
        HTTPException: If the request is rate-limited or Redis is unavailable.
    """
    rate_limit(request, "auth", client_key(request), 120, 60)

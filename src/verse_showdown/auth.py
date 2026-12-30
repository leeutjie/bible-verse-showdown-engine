from uuid import uuid4

from authlib.common.errors import AuthlibBaseError
from authlib.oidc.core import UserInfo
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from httpx import HTTPError
from joserfc.errors import JoseError
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse

from .models import Account
from .names import random_name
from .security import (
    DUMMY_HASH,
    HASHER,
    Db,
    Player,
    check_password,
    clear_session_cookie,
    digest,
    hash_password,
    issue_session,
    limit_auth,
    rate_limit,
    revoke_session,
)

router = APIRouter(prefix="/auth", tags=["authentication"])
# Providers whose name players know. Any other shows as single sign-on.
PROVIDERS = {"https://accounts.google.com": "Google"}


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    password: SecretStr = Field(min_length=1, max_length=128)


class SignInOptions(BaseModel):
    sso: bool
    provider: str | None = None


class Profile(BaseModel):
    id: str
    display_name: str
    is_admin: bool


def profile(account: Account) -> Profile:
    """Build the public profile for an account.

    Args:
        account: Stored account record.

    Returns:
        The account identifier, display name, and administrative access.
    """
    return Profile(id=account.id, display_name=account.display_name, is_admin=account.is_admin)


@router.get("/options")
def options(request: Request) -> SignInOptions:
    """Report which sign-in methods are available.

    Args:
        request: Request with access to the configured OIDC client.

    Returns:
        Whether single sign-on is enabled, and the provider's name when players know it.
    """
    return SignInOptions(
        sso=request.app.state.oauth is not None,
        provider=PROVIDERS.get(request.app.state.settings.oidc_issuer or ""),
    )


@router.post("/signup", status_code=201, dependencies=[Depends(limit_auth)])
def signup(body: Credentials, request: Request, response: Response, db: Db) -> Profile:
    """Create a local account and sign the player in.

    Args:
        body: Username and password to register.
        request: Incoming request, which may carry an existing session.
        response: Response to receive the session cookie.
        db: Request-scoped database session.

    Returns:
        The newly created account's public profile.

    Raises:
        HTTPException: If the username is unavailable.
    """
    account = Account(
        id=uuid4().hex,
        username=body.username.lower(),
        display_name=body.username,
        password_hash=hash_password(body.password.get_secret_value()),
    )
    db.add(account)
    try:
        db.flush()
        result = profile(account)
        issue_session(request, response, db, account)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Username is unavailable.") from None
    return result


@router.post("/login", dependencies=[Depends(limit_auth)])
def login(body: Credentials, request: Request, response: Response, db: Db) -> Profile:
    """Verify local credentials and issue a fresh session.

    Args:
        body: Username and password to verify.
        request: Incoming request used for rate limiting and session rotation.
        response: Response to receive the session cookie.
        db: Request-scoped database session.

    Returns:
        The authenticated account's public profile.

    Raises:
        HTTPException: If authentication fails or the login rate limiter denies access.
    """
    username = body.username.lower()
    rate_limit(request, "username", username, 10, 60)
    query = select(Account).where(Account.username == username)
    account = db.exec(query).one_or_none()
    password_hash = account.password_hash if account and account.password_hash else DUMMY_HASH
    password = body.password.get_secret_value()
    if (
        not check_password(password_hash, password)
        or account is None
        or account.password_hash is None
    ):
        raise HTTPException(401, "Invalid username or password.")
    replacement_hash = hash_password(password) if HASHER.check_needs_rehash(password_hash) else None
    account = db.exec(
        query.with_for_update().execution_options(populate_existing=True)
    ).one_or_none()
    if account is None or account.password_hash != password_hash:
        raise HTTPException(401, "Invalid username or password.")
    if replacement_hash is not None:
        account.password_hash = replacement_hash
    result = profile(account)
    issue_session(request, response, db, account)
    return result


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Db) -> None:
    """Revoke the current session and clear its cookie.

    Args:
        request: Incoming request carrying the session cookie.
        response: Response used to remove the browser cookie.
        db: Request-scoped database session.
    """
    revoke_session(request, db)
    db.commit()
    clear_session_cookie(request, response)


@router.get("/me")
def me(account: Player) -> Profile:
    """Return the signed-in player's public profile.

    Args:
        account: Account resolved from the caller's session cookie.

    Returns:
        The player's account identifier, display name, and administrative access.
    """
    return profile(account)


@router.post("/sso", dependencies=[Depends(limit_auth)])
async def sso(request: Request):
    """Start OpenID Connect sign-in for the browser.

    Args:
        request: Incoming request whose session holds the authorization state.

    Returns:
        The provider's authorization URL.

    Raises:
        HTTPException: If single sign-on is disabled or the provider is unavailable.
    """
    oauth = request.app.state.oauth
    if oauth is None:
        raise HTTPException(404, "Single sign-on is unavailable.")
    try:
        # Keep the redirect URI registered with existing providers across API versions.
        redirect = await oauth.authorize_redirect(
            request, f"{request.app.state.settings.origin}/api/auth/sso/callback"
        )
        return {"authorization_url": redirect.headers["location"]}
    except AuthlibBaseError, HTTPError, ValueError:
        raise HTTPException(503, "The sign-in provider is unavailable.") from None


def complete_sso(request: Request, identity: str) -> RedirectResponse:
    """Find or create the local account for a verified external identity.

    A new account gets a random name, which it also holds as its username. That keeps it
    different from every other player's name, and no name from the provider is stored.

    Args:
        request: Incoming request used to rotate the application session.
        identity: Digest of the verified issuer and subject.

    Returns:
        A redirect to the frontend with the application session cookie.
    """
    response = RedirectResponse("/", status_code=303)
    with Session(request.app.state.database) as db:
        query = select(Account).where(Account.oidc_identity == identity).with_for_update()
        account = db.exec(query).one_or_none()
        for _ in range(5):
            if account is not None:
                break
            name = random_name()
            account = Account(
                id=uuid4().hex, username=name.lower(), oidc_identity=identity, display_name=name
            )
            db.add(account)
            try:
                db.flush()
            except IntegrityError:
                # Either the name is taken or another tab just created this account.
                db.rollback()
                account = db.exec(query).one_or_none()
        if account is None:
            raise HTTPException(409, "Please start single sign-on again.")
        issue_session(request, response, db, account)
    return response


@router.get("/sso/callback", dependencies=[Depends(limit_auth)])
async def sso_callback(request: Request):
    """Complete sign-in after the provider redirects back.

    Args:
        request: Provider callback carrying an authorization code and state.

    Returns:
        A redirect to the frontend with the application session cookie.

    Raises:
        HTTPException: If single sign-on is disabled or identity verification fails.
    """
    oauth = request.app.state.oauth
    if oauth is None:
        raise HTTPException(404, "Single sign-on is unavailable.")
    try:
        token = await oauth.authorize_access_token(request)
        claims = token.get("userinfo")
        if not token.get("id_token") or not isinstance(claims, UserInfo):
            raise ValueError("The provider did not supply a verified ID token.")
        issuer = claims.get("iss")
        subject = claims.get("sub")
        if (
            issuer != request.app.state.settings.oidc_issuer
            or not isinstance(subject, str)
            or not subject
        ):
            raise ValueError("Invalid identity")
    except AuthlibBaseError, HTTPError, JoseError, ValueError:
        raise HTTPException(400, "Single sign-on could not be completed.") from None
    identity = digest(f"{issuer}\0{subject}")
    return await run_in_threadpool(complete_sso, request, identity)

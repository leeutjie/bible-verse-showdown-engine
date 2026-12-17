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
from .security import (
    DUMMY_HASH,
    HASHER,
    Db,
    Player,
    check_password,
    digest,
    issue_session,
    limit_auth,
    rate_limit,
    revoke_session,
    session_cookie,
)

router = APIRouter(prefix="/auth", tags=["authentication"])


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    password: SecretStr = Field(min_length=1, max_length=128)


class Signup(Credentials):
    password: SecretStr = Field(min_length=15, max_length=128)


class Profile(BaseModel):
    id: str
    display_name: str


def profile(account: Account) -> Profile:
    return Profile(id=account.id, display_name=account.display_name)


@router.get("/options")
def options(request: Request) -> dict[str, bool]:
    return {"sso": request.app.state.oauth is not None}


@router.post("/signup", status_code=201, dependencies=[Depends(limit_auth)])
def signup(body: Signup, request: Request, response: Response, db: Db) -> Profile:
    account = Account(
        id=uuid4().hex,
        username=body.username.lower(),
        display_name=body.username,
        password_hash=HASHER.hash(body.password.get_secret_value()),
    )
    db.add(account)
    try:
        db.flush()
        issue_session(request, response, db, account)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Username is unavailable.") from None
    return profile(account)


@router.post("/login", dependencies=[Depends(limit_auth)])
def login(body: Credentials, request: Request, response: Response, db: Db) -> Profile:
    username = body.username.lower()
    rate_limit(request, "username", username, 10, 60)
    account = db.exec(select(Account).where(Account.username == username)).one_or_none()
    password_hash = account.password_hash if account and account.password_hash else DUMMY_HASH
    password = body.password.get_secret_value()
    if (
        not check_password(password_hash, password)
        or account is None
        or account.password_hash is None
    ):
        raise HTTPException(401, "Invalid username or password.")
    if HASHER.check_needs_rehash(account.password_hash):
        account.password_hash = HASHER.hash(password)
    issue_session(request, response, db, account)
    return profile(account)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Db) -> None:
    revoke_session(request, db)
    db.commit()
    response.delete_cookie(
        session_cookie(request),
        httponly=True,
        secure=request.app.state.settings.secure_cookies,
        samesite="lax",
    )


@router.get("/me")
def me(account: Player) -> Profile:
    return profile(account)


@router.post("/sso", dependencies=[Depends(limit_auth)])
async def sso(request: Request):
    oauth = request.app.state.oauth
    if oauth is None:
        raise HTTPException(404, "Single sign-on is unavailable.")
    try:
        redirect = await oauth.authorize_redirect(
            request, f"{request.app.state.settings.origin}/api/auth/sso/callback"
        )
        return {"authorization_url": redirect.headers["location"]}
    except AuthlibBaseError, HTTPError, ValueError:
        raise HTTPException(503, "The sign-in provider is unavailable.") from None


def complete_sso(request: Request, identity: str, name: str) -> RedirectResponse:
    response = RedirectResponse("/", status_code=303)
    with Session(request.app.state.database) as db:
        query = select(Account).where(Account.oidc_identity == identity)
        account = db.exec(query).one_or_none()
        if account is None:
            account = Account(id=uuid4().hex, oidc_identity=identity, display_name=name)
            db.add(account)
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                account = db.exec(query).one()
        issue_session(request, response, db, account)
    return response


@router.get("/sso/callback", dependencies=[Depends(limit_auth)])
async def sso_callback(request: Request):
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
    name = claims.get("name")
    display_name = name.strip()[:60] if isinstance(name, str) else ""
    return await run_in_threadpool(complete_sso, request, identity, display_name or "Player")

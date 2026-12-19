import argparse
from time import time
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, StrictBool
from sqlalchemy import delete, update
from sqlmodel import Session, create_engine, select

from .config import Settings
from .models import Account, LoginSession, ModerationEvent, SoloGame
from .quotes import delete_account_quote_data
from .security import Db, Player, clear_session_cookie, require_recent_session

router = APIRouter(tags=["account management"])


class DeleteProfile(BaseModel):
    confirmation: Literal["DELETE"]


class DeleteAtRequest(DeleteProfile):
    requested: Literal[True]


class BlockAccount(BaseModel):
    blocked: StrictBool


class AdminAccount(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str | None
    display_name: str
    is_admin: bool
    blocked: bool


class AccountPage(BaseModel):
    accounts: list[AdminAccount]
    next_offset: int | None


def require_admin(account: Player) -> Account:
    if not account.is_admin:
        raise HTTPException(403, "Administrator access is required.")
    return account


Admin = Annotated[Account, Depends(require_admin)]


def audit(db: Session, action: str, *, actor_id: str | None, target_id: str | None) -> None:
    db.add(
        ModerationEvent(
            id=uuid4().hex,
            actor_id=actor_id,
            target_id=target_id,
            action=action,
            occurred_at=int(time()),
        )
    )


def revoke_account_sessions(db: Session, account_id: str) -> None:
    db.exec(delete(LoginSession).where(LoginSession.account_id == account_id))


def delete_account(db: Session, account: Account) -> None:
    """Erase the locked account and its data in the caller's transaction."""
    account_id = account.id
    revoke_account_sessions(db, account_id)
    db.exec(delete(SoloGame).where(SoloGame.account_id == account_id))
    delete_account_quote_data(db, account_id)
    db.exec(
        update(ModerationEvent).where(ModerationEvent.actor_id == account_id).values(actor_id=None)
    )
    db.exec(
        update(ModerationEvent)
        .where(ModerationEvent.target_id == account_id)
        .values(target_id=None)
    )
    db.delete(account)


def moderation_target(db: Session, account_id: str) -> Account:
    # Exclude admins before taking the lock. An admin may already hold their own row.
    target = db.exec(
        select(Account).where(Account.id == account_id, ~Account.is_admin).with_for_update()
    ).one_or_none()
    if target is not None:
        return target
    if db.get(Account, account_id) is not None:
        raise HTTPException(403, "Administrator accounts cannot be moderated here.")
    raise HTTPException(404, "Account not found.")


@router.delete("/profile", status_code=204)
def remove_profile(
    body: DeleteProfile, request: Request, response: Response, account: Player, db: Db
) -> None:
    """Permanently remove the profile belonging to a recently signed-in player."""
    require_recent_session(request, db)
    delete_account(db, account)
    db.commit()
    clear_session_cookie(request, response)


@router.get("/admin/accounts")
def list_accounts(
    _admin: Admin,
    db: Db,
    q: Annotated[str, Query(max_length=60)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AccountPage:
    """Search and page through account records exposed to administrators."""
    query = select(Account)
    search = q.strip()
    if search:
        query = query.where(
            Account.display_name.icontains(search, autoescape=True)
            | Account.username.icontains(search, autoescape=True)
        )
    accounts = db.exec(query.order_by(Account.id).offset(offset).limit(limit + 1)).all()
    return AccountPage(
        accounts=[AdminAccount.model_validate(account) for account in accounts[:limit]],
        next_offset=offset + limit if len(accounts) > limit else None,
    )


@router.patch("/admin/accounts/{account_id}")
def set_block(account_id: str, body: BlockAccount, admin: Admin, db: Db) -> AdminAccount:
    """Block or unblock an account and revoke all sessions when blocking."""
    account = moderation_target(db, account_id)
    if account.blocked == body.blocked:
        return AdminAccount.model_validate(account)
    account.blocked = body.blocked
    if body.blocked:
        revoke_account_sessions(db, account.id)
    audit(db, "block" if body.blocked else "unblock", actor_id=admin.id, target_id=account.id)
    result = AdminAccount.model_validate(account)
    db.commit()
    return result


@router.delete("/admin/accounts/{account_id}", status_code=204)
def remove_at_request(account_id: str, body: DeleteAtRequest, admin: Admin, db: Db) -> None:
    """Remove a player's account after an administrator verifies their request."""
    account = moderation_target(db, account_id)
    delete_account(db, account)
    audit(db, "remove", actor_id=admin.id, target_id=None)
    db.commit()


def set_admin(db: Session, account_id: str, enabled: bool) -> None:
    account = db.exec(
        select(Account).where(Account.id == account_id).with_for_update()
    ).one_or_none()
    if account is None:
        raise ValueError("Account not found.")
    if enabled and account.blocked:
        raise ValueError("Unblock the account before granting administrator access.")
    if account.is_admin == enabled:
        return
    account.is_admin = enabled
    revoke_account_sessions(db, account_id)
    audit(db, "grant-admin" if enabled else "revoke-admin", actor_id=None, target_id=account_id)
    db.commit()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Manage administrator access for Bible Verse Showdown."
    )
    parser.add_argument("action", choices=("grant-admin", "revoke-admin"))
    parser.add_argument("account_id", help="Exact application account ID")
    args = parser.parse_args()
    settings = Settings()
    engine = create_engine(settings.database_url.get_secret_value(), pool_pre_ping=True)
    try:
        with Session(engine) as db:
            set_admin(db, args.account_id, enabled=args.action == "grant-admin")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    finally:
        engine.dispose()
    print("Administrator access updated. The account can sign in again.")


if __name__ == "__main__":
    main()

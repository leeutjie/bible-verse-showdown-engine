from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


class Account(SQLModel, table=True):
    id: str = Field(primary_key=True, max_length=32)
    username: str | None = Field(default=None, unique=True, max_length=32)
    display_name: str = Field(max_length=60)
    password_hash: str | None = Field(default=None, max_length=255)
    oidc_identity: str | None = Field(default=None, unique=True, max_length=64)
    is_admin: bool = False
    blocked: bool = False


class ModerationEvent(SQLModel, table=True):
    id: str = Field(primary_key=True, max_length=32)
    actor_id: str | None = Field(
        default=None, foreign_key="account.id", ondelete="SET NULL", max_length=32
    )
    target_id: str | None = Field(
        default=None, foreign_key="account.id", ondelete="SET NULL", max_length=32
    )
    action: str = Field(max_length=16)
    occurred_at: int


class LoginSession(SQLModel, table=True):
    digest: str = Field(primary_key=True, max_length=64)
    account_id: str = Field(foreign_key="account.id", index=True, max_length=32)
    expires_at: int = Field(index=True)


class SoloGame(SQLModel, table=True):
    id: str = Field(primary_key=True, max_length=32)
    account_id: str = Field(foreign_key="account.id", index=True, max_length=32)
    section: str = Field(max_length=32)
    ruleset: str = Field(max_length=32)
    targets: list[str] = Field(sa_column=Column(JSON, nullable=False))
    results: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    verse_limit: int = 10
    hint_step: int = 0
    started_at: int | None = None
    completed_at: int | None = None


class QuoteRoom(SQLModel, table=True):
    code: str = Field(primary_key=True, max_length=8)
    host_id: str = Field(foreign_key="account.id", ondelete="CASCADE", index=True, max_length=32)
    created_at: int
    phase: str = Field(max_length=8)
    ruleset: str = Field(max_length=32)
    quote: str | None = Field(default=None, max_length=500)
    candidates: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class QuotePlayer(SQLModel, table=True):
    room_code: str = Field(
        primary_key=True, foreign_key="quoteroom.code", ondelete="CASCADE", max_length=8
    )
    account_id: str = Field(
        primary_key=True, foreign_key="account.id", ondelete="CASCADE", index=True, max_length=32
    )
    eligible: bool = False
    submitted: bool = False
    guess: str | None = Field(default=None, max_length=80)
    total: int | None = None
    reason: str | None = Field(default=None, max_length=60)
    distance: int | None = None

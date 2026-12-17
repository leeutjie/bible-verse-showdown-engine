from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


class Account(SQLModel, table=True):
    id: str = Field(primary_key=True, max_length=32)
    username: str | None = Field(default=None, unique=True, max_length=32)
    display_name: str = Field(max_length=60)
    password_hash: str | None = Field(default=None, max_length=255)
    oidc_identity: str | None = Field(default=None, unique=True, max_length=64)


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

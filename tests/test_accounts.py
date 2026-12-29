import re
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import sleep, time
from uuid import uuid4

import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_api import ORIGIN, PASSWORD, signup
from test_api import client as client

from verse_showdown import auth, security
from verse_showdown.accounts import set_admin
from verse_showdown.auth import complete_sso
from verse_showdown.models import Account, LoginSession, ModerationEvent, SoloGame
from verse_showdown.names import ADJECTIVES, NOUNS
from verse_showdown.security import SESSION_AGE, digest


def login(browser, username):
    return browser.post("/api/auth/login", json={"username": username, "password": PASSWORD})


def test_admin_account_lifecycle(client):
    admin_username = signup(client)
    admin_id = client.get("/api/auth/me").json()["id"]
    assert client.get("/api/admin/accounts").status_code == 403
    with Session(client.app.state.database) as db:
        set_admin(db, admin_id, enabled=True)
    assert client.get("/api/auth/me").status_code == 401
    assert login(client, admin_username).json()["is_admin"] is True
    assert (
        client.patch(f"/api/admin/accounts/{admin_id}", json={"blocked": True}).status_code == 403
    )

    # Reuse the application's running lifespan while each browser retains its own cookies.
    player = TestClient(client.app, base_url=ORIGIN, headers={"Origin": ORIGIN})
    second = TestClient(client.app, base_url=ORIGIN, headers={"Origin": ORIGIN})
    try:
        username = signup(player)
        profile = player.get("/api/auth/me").json()
        account_id = profile["id"]
        assert profile["is_admin"] is False
        assert login(second, username).status_code == 200
        game_id = player.post("/api/solo/games", json={}).json()["id"]
        listing = client.get("/api/admin/accounts", params={"q": username.upper(), "limit": 1})
        assert listing.json() == {
            "accounts": [
                {
                    "id": account_id,
                    "username": username,
                    "display_name": username,
                    "is_admin": False,
                    "blocked": False,
                }
            ],
            "next_offset": None,
        }

        path = f"/api/admin/accounts/{account_id}"
        assert player.patch(path, json={"blocked": True}).status_code == 403
        assert client.patch(path, json={"blocked": True}).json()["blocked"] is True
        assert client.patch(path, json={"blocked": True}).json()["blocked"] is True
        assert player.get("/api/auth/me").status_code == 401
        assert second.post("/api/solo/games", json={}).status_code == 401
        assert login(player, username).status_code == 403
        assert client.patch(path, json={"blocked": False}).json()["blocked"] is False
        assert second.get("/api/auth/me").status_code == 401
        assert login(player, username).status_code == 200
        assert client.request("DELETE", path, json={"confirmation": "DELETE"}).status_code == 422
        removed = client.request("DELETE", path, json={"confirmation": "DELETE", "requested": True})
        assert removed.status_code == 204
        assert player.get("/api/auth/me").status_code == 401
        assert login(player, username).status_code == 401

        with Session(client.app.state.database) as db:
            assert db.get(Account, account_id) is None
            assert db.get(SoloGame, game_id) is None
            assert (
                db.exec(select(LoginSession).where(LoginSession.account_id == account_id)).all()
                == []
            )
            events = db.exec(
                select(ModerationEvent).where(ModerationEvent.actor_id == admin_id)
            ).all()
            assert sorted(event.action for event in events) == ["block", "remove", "unblock"]
            assert all(event.target_id is None for event in events)
    finally:
        player.close()
        second.close()


def test_profile_deletion_requires_confirmation_and_recent_sign_in(client):
    username = signup(client)
    account_id = client.get("/api/auth/me").json()["id"]
    token = client.cookies.get("vs_session")
    game_id = client.post("/api/solo/games", json={}).json()["id"]
    with Session(client.app.state.database) as db:
        row = db.get(LoginSession, digest(token))
        row.expires_at = int(time()) + SESSION_AGE - 60 * 16
        db.commit()

    confirmed = {"confirmation": "DELETE"}
    assert client.request("DELETE", "/api/profile", json=confirmed).status_code == 403
    assert client.get("/api/auth/me").status_code == 200
    assert login(client, username).status_code == 200
    assert (
        client.request("DELETE", "/api/profile", json={"confirmation": "delete"}).status_code == 422
    )
    assert client.request("DELETE", "/api/profile", json=confirmed).status_code == 204
    assert "vs_session" not in client.cookies
    assert client.get("/api/auth/me").status_code == 401
    with Session(client.app.state.database) as db:
        assert db.get(Account, account_id) is None
        assert db.get(SoloGame, game_id) is None
        assert (
            db.exec(select(LoginSession).where(LoginSession.account_id == account_id)).all() == []
        )


def test_blocked_oidc_account_cannot_receive_new_session(client):
    account_id = uuid4().hex
    identity = digest(uuid4().hex)
    with Session(client.app.state.database) as db:
        db.add(Account(id=account_id, oidc_identity=identity, display_name="Player", blocked=True))
        db.commit()

    request = Request({"type": "http", "app": client.app, "headers": []})
    with pytest.raises(HTTPException) as denied:
        complete_sso(request, identity)
    assert denied.value.status_code == 403
    with Session(client.app.state.database) as db:
        assert (
            db.exec(select(LoginSession).where(LoginSession.account_id == account_id)).all() == []
        )


def test_random_name_is_unique_across_every_account(client, monkeypatch):
    """Give an SSO player another name when a password player already holds the first one."""
    taken = f"Taken{uuid4().hex[:12]}"
    free = f"Free{uuid4().hex[:12]}"
    credentials = {"username": taken, "password": PASSWORD}
    assert client.post("/api/auth/signup", json=credentials).status_code == 201
    names = iter([taken, free])
    monkeypatch.setattr(auth, "random_name", lambda: next(names))
    identity = digest(uuid4().hex)
    complete_sso(Request({"type": "http", "app": client.app, "headers": []}), identity)
    with Session(client.app.state.database) as db:
        account = db.exec(select(Account).where(Account.oidc_identity == identity)).one()
        assert (account.display_name, account.username) == (free, free.lower())

    credentials["username"] = free
    assert client.post("/api/auth/signup", json=credentials).status_code == 409
    assert client.post("/api/auth/login", json=credentials).status_code == 401


def test_every_random_name_is_a_valid_username():
    longest = f"{max(ADJECTIVES, key=len)}{max(NOUNS, key=len)}999"
    assert re.fullmatch(r"[a-zA-Z0-9_]{3,32}", longest)
    assert all(re.fullmatch(r"[A-Z][a-z]+", word) for word in ADJECTIVES + NOUNS)


def test_sign_in_lasts_thirty_days(client):
    signup(client)
    token = client.cookies.get("vs_session")
    with Session(client.app.state.database) as db:
        remaining = db.get(LoginSession, digest(token)).expires_at - int(time())
    assert 60 * 60 * 24 * 30 - 60 < remaining <= 60 * 60 * 24 * 30


def test_a_crowd_shares_two_hashing_slots(monkeypatch):
    """Keep the number of password hashes in memory at two, however many players sign in."""
    lock, running, peak = Lock(), 0, 0

    class Hasher:
        def hash(self, _password):
            nonlocal running, peak
            with lock:
                running += 1
                peak = max(peak, running)
            sleep(0.01)
            with lock:
                running -= 1
            return "hash"

        def verify(self, _encoded, password):
            return bool(self.hash(password))

    monkeypatch.setattr(security, "HASHER", Hasher())
    with ThreadPoolExecutor(12) as crowd:
        signups = [crowd.submit(security.hash_password, "x") for _ in range(12)]
        logins = [crowd.submit(security.check_password, "hash", "x") for _ in range(12)]
        assert [job.result() for job in signups] == ["hash"] * 12
        assert all(job.result() for job in logins)
    assert peak == 2


def test_a_game_records_when_it_started_and_finished(client):
    signup(client)
    before = int(time())
    game_id = client.post("/api/solo/games", json={}).json()["id"]

    def dates():
        with Session(client.app.state.database) as db:
            game = db.get(SoloGame, game_id)
            return game.started_at, game.completed_at

    guess = {"reference": "John 3:16"}
    for number in range(1, 6):
        started, completed = dates()
        assert before <= started <= int(time())
        assert completed is None
        path = f"/api/solo/games/{game_id}/rounds/{number}/guess"
        assert client.put(path, json=guess).status_code == 200
    started, completed = dates()
    assert started <= completed <= int(time())
    assert client.put(path, json=guess).status_code == 200
    assert dates() == (started, completed)

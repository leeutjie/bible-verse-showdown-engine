import os
from collections import Counter
from time import time
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey
from pydantic import SecretStr, ValidationError
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlmodel import Session

from verse_showdown.app import create_app, oidc_client
from verse_showdown.config import Settings
from verse_showdown.models import LoginSession, SoloGame
from verse_showdown.security import digest

ORIGIN = "http://localhost:8000"
PASSWORD = f"playtest-{uuid4().hex}"
ESV_KEY = f"test-esv-{uuid4().hex}"
ESV_NOTICE = "Synthetic attribution <probe-mark> used for integration tests."
ESV_PASSAGE = "Synthetic passage text.\n\nSynthetic publisher notice.\n"
ESV_QUOTA_KEY = "verse-showdown:esv:quota"
ESV_URL = "https://www.esv.org/John+3:16/"
with_esv = pytest.mark.parametrize(
    "client", [{"esv_api_key": ESV_KEY, "esv_copyright_notice": ESV_NOTICE}], indirect=True
)


class RateStore:
    def __init__(self):
        self.counts = Counter()

    def eval(self, _script, _count, key, lifetime):
        self.counts[key] += 1
        return self.counts[key], lifetime

    def close(self):
        pass


@pytest.fixture
def client(tmp_path, monkeypatch, request):
    database = os.environ.get("TEST_DATABASE_URL", f"sqlite:///{tmp_path / 'test.sqlite3'}")
    monkeypatch.setenv("VERSE_DATABASE_URL", database)
    command.upgrade(Config("alembic.ini"), "head")
    app = create_app(
        Settings(
            database_url=database,
            redis_url="redis://localhost:6379/0",
            session_secret=uuid4().hex,
            origin=ORIGIN,
            **({"esv_api_key": None, "esv_copyright_notice": ""} | getattr(request, "param", {})),
        )
    )
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as browser:
        app.state.redis = RateStore()
        yield browser


def signup(client):
    username = f"player_{uuid4().hex[:16]}"
    response = client.post("/api/auth/signup", json={"username": username, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return username


def test_account_flow_and_session_revocation(client):
    assert client.get("/").status_code == 200
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    username = signup(client)
    original_token = client.cookies.get("vs_session")
    with Session(client.app.state.database) as db:
        assert db.get(LoginSession, original_token) is None
        assert db.get(LoginSession, digest(original_token)) is not None
    profile = client.get("/api/auth/me")
    assert profile.json()["display_name"] == username
    assert profile.headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in profile.headers["Content-Security-Policy"]
    assert (
        client.post(
            "/api/auth/signup", json={"username": username, "password": PASSWORD}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/auth/login", json={"username": username, "password": "incorrect"}
        ).status_code
        == 401
    )
    logged_in = client.post(
        "/api/auth/login", json={"username": username.upper(), "password": PASSWORD}
    )
    assert logged_in.status_code == 200
    assert client.cookies.get("vs_session") != original_token
    assert "HttpOnly" in logged_in.headers["Set-Cookie"]
    with Session(client.app.state.database) as db:
        assert db.get(LoginSession, digest(original_token)) is None
    assert client.post("/api/auth/logout", json={}).status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_rejects_cross_origin_large_requests_and_does_not_echo_passwords(client):
    assert (
        client.post(
            "/api/auth/logout", json={}, headers={"Origin": "https://other.test"}
        ).status_code
        == 403
    )
    assert client.post("/api/auth/signup", content=" " * 17_000).status_code == 413
    response = client.post(
        "/api/auth/signup", json={"username": "test", "password": "short_secret"}
    )
    assert response.status_code == 422
    assert "short_secret" not in response.text


def test_redis_limits_and_fail_closed(client, monkeypatch):
    assert all(client.post("/api/auth/sso", json={}).status_code == 404 for _ in range(25))
    limited = client.post("/api/auth/sso", json={})
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "60"

    def unavailable(*_args):
        raise RedisConnectionError

    monkeypatch.setattr(client.app.state.redis, "eval", unavailable)
    assert client.get("/api/solo/sections").status_code == 503


def test_oidc_checks_state_nonce_and_identity(client, monkeypatch):
    issuer = "https://id.example.test"
    monkeypatch.setattr(client.app.state.settings, "oidc_issuer", issuer)
    monkeypatch.setattr(client.app.state.settings, "oidc_client_id", "playtest-client")
    monkeypatch.setattr(client.app.state.settings, "oidc_client_secret", SecretStr(uuid4().hex))
    provider = oidc_client(client.app.state.settings)
    key = RSAKey.generate_key(2048, private=True)
    metadata = AsyncMock(
        return_value={
            "issuer": issuer,
            "authorization_endpoint": f"{issuer}/authorize",
            "jwks": {"keys": [key.as_dict(private=False)]},
        }
    )
    monkeypatch.setattr(provider, "load_server_metadata", metadata)
    exchange = AsyncMock()
    monkeypatch.setattr(provider, "fetch_access_token", exchange)
    monkeypatch.setattr(client.app.state, "oauth", provider)

    def start():
        response = client.post("/api/auth/sso", json={})
        assert response.status_code == 200
        params = parse_qs(urlsplit(response.json()["authorization_url"]).query)
        assert params["code_challenge_method"] == ["S256"]
        assert params["redirect_uri"] == [f"{ORIGIN}/api/auth/sso/callback"]
        return params["state"][0], params["nonce"][0]

    def callback(state):
        return client.get(
            "/api/auth/sso/callback",
            params={"state": state, "code": "test-code"},
            follow_redirects=False,
        )

    def token(nonce):
        return jwt.encode(
            {"alg": "RS256"},
            {
                "iss": issuer,
                "sub": "stable-subject",
                "name": "Dana",
                "aud": "playtest-client",
                "nonce": nonce,
                "iat": int(time()),
                "exp": int(time()) + 60,
            },
            key,
        )

    state, nonce = start()
    assert callback("wrong-state").status_code == 400
    assert exchange.await_count == 0
    exchange.return_value = {"id_token": token("incorrect-nonce"), "access_token": uuid4().hex}
    assert callback(state).status_code == 400
    assert client.get("/api/auth/me").status_code == 401

    state, nonce = start()
    exchange.return_value = {"id_token": token(nonce), "access_token": uuid4().hex}
    assert callback(state).status_code == 303
    assert len(exchange.await_args.kwargs["code_verifier"]) >= 43
    assert client.get("/api/auth/me").json()["display_name"] == "Dana"
    assert callback(state).status_code == 400


def test_solo_game_reveal_retry_and_isolation(client):
    signup(client)
    created = client.post("/api/solo/games", json={"section": "gospels"})
    assert created.status_code == 201
    game = created.json()
    assert game["last_result"] is None
    assert set(game["clue"]) == {"text", "number"}
    assert "targets" not in game
    game_id = game["id"]
    path = f"/api/solo/games/{game_id}"
    with Session(client.app.state.database) as db:
        target, *_ = db.get(SoloGame, game_id).targets

    assert client.post("/api/solo/guess-preview", json={"reference": "John 3"}).json() == {
        "reference": "John 3"
    }
    assert client.put(f"{path}/rounds/2/guess", json={"reference": target}).status_code == 409
    assert client.put(f"{path}/rounds/1/guess", json={"reference": "?"}).status_code == 422
    scored = client.put(f"{path}/rounds/1/guess", json={"reference": target})
    assert scored.status_code == 200
    assert scored.json()["last_result"]["answer"] == target
    assert scored.json()["total"] == 1000
    assert client.put(f"{path}/rounds/1/guess", json={"reference": target}).json() == scored.json()
    assert client.put(f"{path}/rounds/1/guess", json={"reference": ""}).status_code == 409

    for number in range(2, 6):
        scored = client.put(f"{path}/rounds/{number}/guess", json={"reference": ""})
        assert scored.status_code == 200
        assert scored.json()["last_result"]["total"] == 0
    assert scored.json()["clue"] is None
    assert client.get(path).json()["total"] == 1000
    signup(client)
    assert client.get(path).status_code == 404


def test_real_redis_lua_when_service_is_available():
    url = os.environ.get("TEST_REDIS_URL")
    if not url:
        pytest.skip("Set TEST_REDIS_URL for a real Redis test.")
    from verse_showdown.security import RATE_WINDOW

    key = f"verse-showdown:test:{uuid4().hex}"
    with Redis.from_url(url, socket_timeout=2) as service:
        first, first_ttl = service.eval(RATE_WINDOW, 1, key, 10)
        second, second_ttl = service.eval(RATE_WINDOW, 1, key, 10)
        assert (first, second) == (1, 2)
        assert 0 < second_ttl <= first_ttl <= 10


def start_esv_test_round(client, monkeypatch):
    signup(client)
    monkeypatch.setattr(
        client.app.state.corpus,
        "draw",
        lambda *_: ["John 3:16", "John 3:17", "John 3:18", "John 3:19", "John 3:20"],
    )
    game = client.post("/api/solo/games", json={"section": "gospels"}).json()
    return f"/api/solo/games/{game['id']}/rounds/1"


def set_esv_quota(client, monkeypatch, *, retry_after=0, unavailable=False):
    normal_eval = client.app.state.redis.eval

    def eval_script(script, keys, key, *args):
        if key == ESV_QUOTA_KEY:
            if unavailable:
                raise RedisConnectionError
            return retry_after
        return normal_eval(script, keys, key, *args)

    monkeypatch.setattr(client.app.state.redis, "eval", eval_script)


def test_esv_requires_site_notice_when_configured():
    with pytest.raises(ValidationError, match="VERSE_ESV_COPYRIGHT_NOTICE"):
        Settings(
            database_url="sqlite://",
            redis_url="redis://localhost:6379/0",
            session_secret=uuid4().hex,
            esv_api_key=ESV_KEY,
            esv_copyright_notice="",
        )


def test_esv_link_works_without_key(client, monkeypatch):
    round_path = start_esv_test_round(client, monkeypatch)
    reveal = client.put(f"{round_path}/guess", json={"reference": "John 3:16"}).json()
    assert reveal["last_result"]["esv_url"] == ESV_URL
    assert reveal["last_result"]["esv_available"] is False
    assert client.get(f"{round_path}/esv").status_code == 503


@with_esv
def test_esv_reference_is_owned_revealed_on_demand_and_never_persisted(client, monkeypatch):
    requests = []

    def passage(request):
        requests.append(request)
        assert request.url.host == "api.esv.org"
        assert request.url.path == "/v3/passage/text/"
        assert request.url.params["q"] == "43003016"
        assert request.url.params["include-copyright"] == "true"
        assert request.headers["Authorization"] == f"Token {ESV_KEY}"
        return httpx.Response(
            200, json={"parsed": [[43003016, 43003016]], "passages": [ESV_PASSAGE]}
        )

    with httpx.Client(transport=httpx.MockTransport(passage)) as esv:
        monkeypatch.setattr(client.app.state, "esv_http", esv)
        set_esv_quota(client, monkeypatch)
        round_path = start_esv_test_round(client, monkeypatch)
        assert client.get(f"{round_path}/esv").status_code == 404
        reveal = client.put(f"{round_path}/guess", json={"reference": "John 3:16"}).json()
        assert reveal["total"] == 1000
        assert reveal["last_result"]["esv_url"] == ESV_URL
        assert reveal["last_result"]["esv_available"] is True
        assert client.get(f"{round_path.replace('/rounds/1', '/rounds/2')}/esv").status_code == 404
        assert requests == []

        reference = client.get(f"{round_path}/esv")
        assert reference.status_code == 200
        assert reference.json() == {"text": ESV_PASSAGE, "url": ESV_URL}
        assert reference.headers["Cache-Control"] == "no-store"
        assert ESV_KEY not in reference.text
        with Session(client.app.state.database) as db:
            game = db.get(SoloGame, reveal["id"])
            assert ESV_PASSAGE not in str(game.results)
            assert game.results[0]["total"] == 1000

        signup(client)
        assert client.get(f"{round_path}/esv").status_code == 404
        assert len(requests) == 1


@with_esv
@pytest.mark.parametrize(
    ("provider_status", "provider_body", "expected"),
    [
        (200, {"parsed": [[43003016, 43003017]], "passages": [ESV_PASSAGE]}, 404),
        (200, {"parsed": [[43003017, 43003017]], "passages": [ESV_PASSAGE]}, 404),
        (200, {"parsed": [[43003016, 43003016]], "passages": []}, 404),
        (502, {"detail": ESV_PASSAGE}, 503),
    ],
)
def test_esv_rejects_other_ranges_empty_passages_and_provider_failures(
    client, monkeypatch, provider_status, provider_body, expected
):
    round_path = start_esv_test_round(client, monkeypatch)
    assert client.put(f"{round_path}/guess", json={"reference": ""}).status_code == 200
    set_esv_quota(client, monkeypatch)
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(provider_status, json=provider_body))
    ) as esv:
        monkeypatch.setattr(client.app.state, "esv_http", esv)
        response = client.get(f"{round_path}/esv")
    assert response.status_code == expected
    assert ESV_PASSAGE not in response.text


@with_esv
def test_esv_quota_failures_do_not_call_crossway(client, monkeypatch):
    def unexpected(_):
        pytest.fail("ESV request should be blocked by the global quota")

    round_path = start_esv_test_round(client, monkeypatch)
    assert client.put(f"{round_path}/guess", json={"reference": ""}).status_code == 200
    with httpx.Client(transport=httpx.MockTransport(unexpected)) as esv:
        monkeypatch.setattr(client.app.state, "esv_http", esv)
        set_esv_quota(client, monkeypatch, retry_after=12)
        denied = client.get(f"{round_path}/esv")
        assert denied.status_code == 429
        assert denied.headers["Retry-After"] == "12"

        # Keep the original application limiter in place when replacing the provider limiter.
        with monkeypatch.context() as provider_down:
            set_esv_quota(client, provider_down, unavailable=True)
            assert client.get(f"{round_path}/esv").status_code == 503


@with_esv
def test_esv_copyright_page_escapes_configured_notice(client):
    attribution = client.get("/esv-attribution")
    assert attribution.status_code == 200
    assert "&lt;probe-mark&gt;" in attribution.text
    assert "<probe-mark>" not in attribution.text


@pytest.mark.parametrize(
    ("limit", "age_seconds", "window_seconds"),
    [(60, 0, 60), (1000, 120, 3600), (5000, 7200, 86400)],
)
def test_real_redis_esv_limit_when_service_is_available(limit, age_seconds, window_seconds):
    url = os.environ.get("TEST_REDIS_URL")
    if not url:
        pytest.skip("Set TEST_REDIS_URL for a real Redis test.")
    from verse_showdown.esv import ESV_QUOTA

    key = f"verse-showdown:esv:test:{uuid4().hex}"
    with Redis.from_url(url, socket_timeout=2) as service:
        try:
            seconds, microseconds = service.time()
            score = (seconds - age_seconds) * 1000 + microseconds // 1000
            service.zadd(key, {str(i): score for i in range(limit - 1)})
            assert service.eval(ESV_QUOTA, 1, key, "last-slot") == 0
            retry = service.eval(ESV_QUOTA, 1, key, "over-quota")
            assert 0 < retry <= window_seconds - age_seconds
            assert service.zcard(key) == limit
            assert service.ttl(key) > 0
        finally:
            service.delete(key)

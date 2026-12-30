import os
import re
from base64 import b64encode
from collections import Counter
from hashlib import sha256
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
        """Initialize empty counters for the fake Redis store."""
        self.counts = Counter()

    def eval(self, _script, _count, key, lifetime):
        """Increment a test rate counter and return its configured window.

        Args:
            _script: Lua command ignored by the test store.
            _count: Redis key count ignored by the test store.
            key: Counter to increment.
            lifetime: Window duration to return as the simulated time to live.

        Returns:
            The updated count and simulated time to live.
        """
        self.counts[key] += 1
        return self.counts[key], lifetime

    def close(self):
        """Provide the close method expected by application teardown."""
        pass


@pytest.fixture
def client(tmp_path, monkeypatch, request):
    """Start a migrated test app with an isolated rate store.

    Args:
        tmp_path: Temporary directory for the SQLite fallback.
        monkeypatch: Fixture that sets the migration database URL.
        request: Pytest request supplying optional ESV settings.

    Yields:
        A test client configured with the local browser origin.
    """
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
    """Register a unique test account and keep its authenticated cookies.

    Args:
        client: Test client that will submit the registration.

    Returns:
        The generated username.
    """
    username = f"player_{uuid4().hex[:16]}"
    response = client.post("/api/auth/signup", json={"username": username, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return username


def test_api_docs_browser_policies(client):
    """Verify both docs can load their viewer without changing the game policy."""
    swagger = client.get("/docs")
    redoc = client.get("/redoc")
    schema = client.get("/openapi.json")
    assert swagger.status_code == redoc.status_code == schema.status_code == 200
    assert "url: '/openapi.json'" in swagger.text
    assert '<redoc spec-url="/openapi.json">' in redoc.text
    assert {"/docs", "/redoc"}.isdisjoint(schema.json()["paths"])

    swagger_policy = swagger.headers["Content-Security-Policy"]
    initializer = swagger.content.split(b"<script>", 1)[1].split(b"</script>", 1)[0]
    initializer_hash = b64encode(sha256(initializer).digest()).decode("ascii")
    assert f"'sha256-{initializer_hash}'" in swagger_policy
    assert "swagger-ui-bundle.js" in swagger_policy
    assert "swagger-ui.css" in swagger_policy

    redoc_policy = redoc.headers["Content-Security-Policy"]
    assert "redoc.standalone.js; style-src 'self' 'unsafe-inline'" in redoc_policy
    assert "worker-src blob:" in redoc_policy
    game_policy = client.get("/").headers["Content-Security-Policy"]
    assert swagger_policy.startswith(f"{game_policy}; ")
    assert redoc_policy.startswith(f"{game_policy}; ")
    assert schema.headers["Content-Security-Policy"] == game_policy
    assert "cdn.jsdelivr.net" not in game_policy


def test_v1_metadata_and_aliases(client):
    """Advertise v1 and keep legacy routes on the same guarded application session."""
    schema = client.get("/openapi.json").json()
    assert schema["info"]["version"] == "v1"
    assert all(path.startswith("/api/v1/") for path in schema["paths"])
    assert "/api/v1/auth/sso/callback" in schema["paths"]
    assert "/api/v1/auth/me" in schema["paths"]
    metadata = client.get("/api/v1/meta")
    assert metadata.json() == {"api_version": "v1", "esv_attribution_available": False}
    assert metadata.headers["Cache-Control"] == "no-store"
    assert client.get("/api/v2/solo/sections").status_code == 404

    credentials = {"username": f"player_{uuid4().hex[:16]}", "password": PASSWORD}
    assert (
        client.post(
            "/api/v1/auth/signup", json=credentials, headers={"Origin": "https://other.test"}
        ).status_code
        == 403
    )
    assert client.post("/api/v1/auth/signup", json=credentials).status_code == 201
    legacy_profile = client.get("/api/auth/me")
    assert legacy_profile.status_code == 200
    assert client.get("/api/v1/auth/me").json() == legacy_profile.json()
    assert client.post("/api/auth/logout", json={}).status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_account_flow_and_session_revocation(client):
    """Verify signup, login, session rotation, and logout revoke the expected tokens."""
    page = client.get("/")
    assert page.status_code == 200
    script = re.search(r'<script[^>]*\bsrc="(/assets/[^\"]+\.js)"', page.text)
    assert script is not None
    assert client.get(script[1]).status_code == 200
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
    """Verify browser request guards and password redaction in validation errors."""
    assert (
        client.post(
            "/api/auth/logout", json={}, headers={"Origin": "https://other.test"}
        ).status_code
        == 403
    )
    assert client.post("/api/auth/signup", content=" " * 17_000).status_code == 413
    oversized_password = "test-password-" * 12
    response = client.post(
        "/api/auth/signup", json={"username": "test", "password": oversized_password}
    )
    assert response.status_code == 422
    assert oversized_password not in response.text


def test_signup_and_login_accept_a_one_character_password(client):
    """Verify signup and login accept short passwords and reject an empty signup password."""
    username = f"player_{uuid4().hex[:16]}"
    credentials = {"username": username, "password": "x"}
    assert client.post("/api/auth/signup", json=credentials | {"password": ""}).status_code == 422
    assert client.post("/api/auth/signup", json=credentials).status_code == 201
    assert client.post("/api/auth/logout", json={}).status_code == 204
    assert client.post("/api/auth/login", json=credentials).status_code == 200


def test_redis_limits_and_fail_closed(client, monkeypatch):
    """Verify throttling and the service error returned when Redis is unavailable."""
    assert all(client.post("/api/auth/sso", json={}).status_code == 404 for _ in range(60))
    assert all(client.post("/api/v1/auth/sso", json={}).status_code == 404 for _ in range(60))
    limited = client.post("/api/v1/auth/sso", json={})
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "60"

    def unavailable(*_args):
        """Simulate a Redis connection failure."""
        raise RedisConnectionError

    monkeypatch.setattr(client.app.state.redis, "eval", unavailable)
    assert client.get("/api/solo/sections").status_code == 503


def test_production_host_and_proxy_trust():
    origin = "https://play.example.test"
    proxy_ip = "172.30.80.2"
    player_ips = ("192.0.2.10", "192.0.2.11")
    app = create_app(
        Settings(
            database_url="sqlite://",
            redis_url="redis://localhost:6379/0",
            session_secret=uuid4().hex,
            origin=origin,
            trusted_proxy_ip=proxy_ip,
        )
    )
    app.state.redis = RateStore()
    for address in player_ips:
        browser = TestClient(app, base_url=origin, client=(proxy_ip, 1234))
        response = browser.get("/api/v1/meta", headers={"X-Forwarded-For": address})
        assert response.status_code == 200
        assert response.headers["Strict-Transport-Security"] == "max-age=31536000"

    other_peer = "172.30.80.3"
    direct = TestClient(app, base_url=origin, client=(other_peer, 1234))
    assert direct.get("/healthz", headers={"Host": "unexpected.test"}).status_code == 400
    assert direct.get("/api/v1/meta", headers={"X-Forwarded-For": player_ips[0]}).status_code == 200
    assert app.state.redis.counts == {
        f"verse-showdown:rate:api:{digest(address)}": 1 for address in (*player_ips, other_peer)
    }


def test_v1_shares_the_quote_polling_limit(client):
    """Use the quote polling budget for GET room state on both API prefixes."""
    for prefix in ("/api", "/api/v1"):
        assert client.get(f"{prefix}/quote/rooms/ABCD2345").status_code == 401
    room_counts = [
        count for key, count in client.app.state.redis.counts.items() if "quote-state-ip" in key
    ]
    assert room_counts == [2]


def test_oidc_checks_state_nonce_and_identity(client, monkeypatch):
    """Verify OIDC state and nonce validation and session issuance using a synthetic provider."""
    issuer = "https://id.example.test"
    monkeypatch.setattr(client.app.state.settings, "oidc_issuer", issuer)
    monkeypatch.setattr(client.app.state.settings, "oidc_client_id", "playtest-client")
    monkeypatch.setattr(client.app.state.settings, "oidc_client_secret", SecretStr(uuid4().hex))
    assert client.get("/api/v1/auth/options").json() == {"sso": False, "provider": None}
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
    assert client.get("/api/v1/auth/options").json() == {"sso": True, "provider": None}

    def start():
        """Start test sign-in and extract the provider redirect parameters.

        Returns:
            The state and nonce from the generated authorization URL.
        """
        response = client.post("/api/v1/auth/sso", json={})
        assert response.status_code == 200
        params = parse_qs(urlsplit(response.json()["authorization_url"]).query)
        assert params["code_challenge_method"] == ["S256"]
        assert params["scope"] == ["openid"]
        assert params["redirect_uri"] == [f"{ORIGIN}/api/auth/sso/callback"]
        return params["state"][0], params["nonce"][0]

    def callback(state):
        """Simulate the provider redirect without following the frontend redirect.

        Args:
            state: State parameter to send back to the application.

        Returns:
            The application's response to the callback.
        """
        return client.get(
            "/api/auth/sso/callback",
            params={"state": state, "code": "test-code"},
            follow_redirects=False,
        )

    def token(nonce):
        """Sign a synthetic provider ID token.

        Args:
            nonce: Nonce claim to embed in the token.

        Returns:
            The encoded ID token signed with the test key.
        """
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
    name = client.get("/api/auth/me").json()["display_name"]
    assert re.fullmatch(r"([A-Z][a-z]+){2}[1-9][0-9]{2}", name)
    assert callback(state).status_code == 400

    client.cookies.delete("vs_session")
    state, nonce = start()
    exchange.return_value = {"id_token": token(nonce), "access_token": uuid4().hex}
    assert callback(state).status_code == 303
    assert client.get("/api/auth/me").json()["display_name"] == name


def test_google_is_named_on_the_sign_in_page(client, monkeypatch):
    monkeypatch.setattr(client.app.state.settings, "oidc_issuer", "https://accounts.google.com")
    monkeypatch.setattr(client.app.state, "oauth", object())
    assert client.get("/api/v1/auth/options").json() == {"sso": True, "provider": "Google"}


def test_verse_hint_limit_penalty_and_retry(client):
    """Verify verse caps, persisted hint steps, and one-time penalties on retry."""
    signup(client)
    assert client.post("/api/solo/games", json={"verse_limit": 11}).status_code == 422
    game = client.post("/api/solo/games", json={"verse_limit": 7}).json()
    path = f"/api/solo/games/{game['id']}"
    with Session(client.app.state.database) as db:
        stored = db.get(SoloGame, game["id"])
        stored.targets = ["John 3:36", *stored.targets[1:]]
        db.commit()

    first = client.put(f"{path}/rounds/1/hints/1", json={}).json()
    assert (first["hint_penalty"], len(first["clue"]["text"].splitlines())) == (100, 5)
    assert client.put(f"{path}/rounds/1/hints/1", json={}).json() == first
    second = client.put(f"{path}/rounds/1/hints/2", json={}).json()
    assert (second["hint_penalty"], len(second["clue"]["text"].splitlines())) == (200, 7)
    assert not second["can_expand"]
    assert client.get(path).json() == second
    assert client.put(f"{path}/rounds/1/hints/3", json={}).status_code == 409
    scored = client.put(f"{path}/rounds/1/guess", json={"reference": "John 3:36"}).json()
    assert (scored["total"], scored["last_result"]["hint_penalty"], scored["hint_step"]) == (
        800,
        200,
        0,
    )
    assert client.put(f"{path}/rounds/1/hints/2", json={}).status_code == 409


def test_solo_game_reveal_retry_and_isolation(client):
    """Verify round scoring, replay handling, and isolation between accounts."""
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
    second_game = client.post("/api/solo/games", json={"section": "all"}).json()
    first_page = client.get("/api/solo/games?limit=1").json()
    assert first_page["next_offset"] == 1
    second_page = client.get("/api/solo/games?limit=1&offset=1").json()
    assert second_page["next_offset"] is None
    games = {item["id"]: item for item in first_page["games"] + second_page["games"]}
    assert set(games) == {game_id, second_game["id"]}
    assert games[game_id]["completed"] == 5
    assert games[game_id]["total"] == 1000
    assert set(games[game_id]) == {"id", "section", "ruleset", "rounds", "completed", "total"}
    signup(client)
    assert client.get(path).status_code == 404
    assert client.get("/api/solo/games").json() == {"games": [], "next_offset": None}


def test_real_redis_lua_when_service_is_available():
    """Verify that Redis increments the rate counter and applies its expiration."""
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
    """Open a game with a fixed sequence of references for ESV testing.

    Args:
        client: Test client used to register an account and start the game.
        monkeypatch: Fixture used to replace random verse selection.

    Returns:
        The API path for the first round.
    """
    signup(client)
    monkeypatch.setattr(
        client.app.state.corpus,
        "draw",
        lambda *_: ["John 3:16", "John 3:17", "John 3:18", "John 3:19", "John 3:20"],
    )
    game = client.post("/api/solo/games", json={"section": "gospels"}).json()
    return f"/api/solo/games/{game['id']}/rounds/1"


def set_esv_quota(client, monkeypatch, *, retry_after=0, unavailable=False):
    """Stub the ESV quota while preserving the other request limits.

    Args:
        client: Test client with the Redis store to patch.
        monkeypatch: Fixture used to replace the store's eval method.
        retry_after: Synthetic number of seconds to retry after quota exhaustion.
        unavailable: Whether the quota lookup should raise a connection error.
    """
    normal_eval = client.app.state.redis.eval

    def eval_script(script, keys, key, *args):
        """Return the configured ESV quota result or delegate other Redis calls.

        Args:
            script: Lua script supplied by the application.
            keys: Number of Redis keys in the call.
            key: Redis key to inspect.
            *args: Remaining arguments to pass to the original evaluator.

        Returns:
            The ESV retry interval or the original evaluator's result.

        Raises:
            RedisConnectionError: If the ESV counter is configured to be unavailable.
        """
        if key == ESV_QUOTA_KEY:
            if unavailable:
                raise RedisConnectionError
            return retry_after
        return normal_eval(script, keys, key, *args)

    monkeypatch.setattr(client.app.state.redis, "eval", eval_script)


def test_esv_requires_site_notice_when_configured():
    """Verify that an ESV API key requires a site attribution notice."""
    with pytest.raises(ValidationError, match="VERSE_ESV_COPYRIGHT_NOTICE"):
        Settings(
            database_url="sqlite://",
            redis_url="redis://localhost:6379/0",
            session_secret=uuid4().hex,
            esv_api_key=ESV_KEY,
            esv_copyright_notice="",
        )


def test_esv_link_works_without_key(client, monkeypatch):
    """Verify a revealed answer has an ESV.org link with inline lookup disabled."""
    round_path = start_esv_test_round(client, monkeypatch)
    reveal = client.put(f"{round_path}/guess", json={"reference": "John 3:16"}).json()
    assert reveal["last_result"]["esv_url"] == ESV_URL
    assert reveal["last_result"]["esv_available"] is False
    assert client.get(f"{round_path}/esv").status_code == 503


@with_esv
def test_esv_reference_is_owned_revealed_on_demand_and_never_persisted(client, monkeypatch):
    """Verify ESV text requires ownership and reveal, and is fetched without persistence."""
    requests = []

    def passage(request):
        """Validate the outgoing ESV request and respond with synthetic passage text.

        Args:
            request: HTTP request captured by the mock transport.

        Returns:
            An exact-reference response with a synthetic copyright notice.
        """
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
    """Verify that invalid or failed provider responses produce sanitized API errors."""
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
    """Verify quota exhaustion and Redis errors block upstream ESV requests."""

    def unexpected(_):
        """Fail the test if a blocked request reaches the ESV transport."""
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
    """Verify that the attribution page escapes markup in the configured notice."""
    assert client.get("/api/v1/meta").json()["esv_attribution_available"] is True
    attribution = client.get("/esv-attribution")
    assert attribution.status_code == 200
    assert "&lt;probe-mark&gt;" in attribution.text
    assert "<probe-mark>" not in attribution.text


@pytest.mark.parametrize(
    ("limit", "age_seconds", "window_seconds"),
    [(60, 0, 60), (1000, 120, 3600), (5000, 7200, 86400)],
)
def test_real_redis_esv_limit_when_service_is_available(limit, age_seconds, window_seconds):
    """Verify each rolling quota and its retry interval against a real Redis service."""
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

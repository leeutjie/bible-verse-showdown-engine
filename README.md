# Bible Verse Showdown
An engine for playing a Bible verse game with your friends! 

## Run the playtest

The browser app offers five-round ASV solo practice, resumable games, and multiplayer quote rooms. Sign in with a username and password or a configured OpenID Connect provider. The public [How to Play guide](http://localhost:8000/how-to-play) explains both modes and scoring. [About](http://localhost:8000/about) includes API information and copyright. Use Docker Compose from the repository root.

1. Copy `.env.example` to `.env` and set unique values for `POSTGRES_ADMIN_PASSWORD`, `POSTGRES_APP_PASSWORD` and `VERSE_SESSION_SECRET`. Generate a fresh hexadecimal value for each with `python -c "import secrets; print(secrets.token_hex(32))"`.
2. Run `docker compose up --build`. Compose starts PostgreSQL and Redis, applies Alembic migrations and starts the app.
3. Open [Bible Verse Showdown](http://localhost:8000). Use [Swagger UI](http://localhost:8000/docs) to try API requests, [ReDoc](http://localhost:8000/redoc) to browse the reference, or download the [OpenAPI schema](http://localhost:8000/openapi.json). The docs pages load their viewer assets from external CDNs.

Set **Maximum verses per clue** when starting a solo game. Each round starts with one verse. **Add context** expands the clue within its chapter up to twice, costs 100 points each time, and respects the selected limit of 1–10 verses.

For OIDC, register an application with your provider. Add `VERSE_OIDC_ISSUER`, `VERSE_OIDC_CLIENT_ID` and `VERSE_OIDC_CLIENT_SECRET` to `.env` and register the exact callback `<VERSE_ORIGIN>/api/auth/sso/callback`. The provider needs to support OpenID Connect and authorization code with PKCE. The UI shows the sign-in button when all three settings are configured. The app asks the provider for no name or email address, and gives each new player a random name such as `JoyfulSparrow482`. A sign-in lasts 30 days. Local accounts use usernames. Adding email verification, recovery and account linking would be separate work.

Local Compose binds the web application to loopback and keeps the database and Redis on an internal network. The game is hosted at [scripture.louisbecker.dev](https://scripture.louisbecker.dev), and the [production deployment runbook](docs/deployment.md) covers how a push to `main` gets there. Outside the supplied production overlay, set `VERSE_ORIGIN` to the public HTTPS origin and `VERSE_TRUSTED_PROXY_IP` to the single address of the proxy that sets the forwarded headers. The app uses secure cookies for HTTPS origins, validates the request host, and checks the origin of API writes.

## Multiplayer

Open **Multiplayer**, create a room and share the join code with signed-in players. Enter the quote once the group is ready. Players on the roster submit a Bible reference and can change it until the host locks guesses. **Reveal** shows the ASV candidates with match scores, the selected reference and the round standings. The highest-ranked candidate is the scoring target and is fixed when guessing opens. A broad quote with more than 50 matches needs a longer excerpt. [Quote round decision](docs/adr/ADR-0020.md)

## API clients

Use `/api/v1` as the base path. `GET /api/v1/meta` reports the active API version. The [OpenAPI schema](http://localhost:8000/openapi.json) describes the versioned endpoints, and the earlier `/api/*` paths continue to work for compatibility. [API versioning decision](docs/adr/ADR-0023.md)

To use protected endpoints from a script, sign in via `POST /api/v1/auth/login` with the username and password as JSON and keep the returned session cookie in your HTTP client. Send that cookie on protected requests. For writes, send `Origin` set to the deployment's `VERSE_ORIGIN` value, such as `http://localhost:8000` in local development. Browser integrations use the app's origin. OpenID Connect provider registrations still use `/api/auth/sso/callback`.

## Profiles and moderation

Players can permanently delete their profile after signing in again if their session is older than 15 minutes. A deployment operator can grant or revoke administrator permissions for an existing account. Use the account ID from `/api/v1/auth/me` for the intended account.

```sh
docker compose exec app python -m verse_showdown.accounts grant-admin ACCOUNT_ID
docker compose exec app python -m verse_showdown.accounts revoke-admin ACCOUNT_ID
```

Role changes revoke the account's current sessions. Sign in again after a grant to use the admin panel. Administrators can block or unblock players and can delete a player account after verifying the player's request. Blocking immediately revokes the player's current sessions. Deletion clears app account data, owned games and quote-room contributions. [Account lifecycle decision](docs/adr/ADR-0019.md)

## Frontend development and hosting

Docker builds the React app with Node 22 and serves it through FastAPI. The [frontend ADR](docs/adr/ADR-0018.md) records the framework comparison and an AWS Lightsail deployment path, with Supabase Free as an optional PostgreSQL host for a playtest. The app also needs Redis. The browser connects to FastAPI even when the database is hosted separately.

For frontend development, set `VERSE_ORIGIN=http://127.0.0.1:5173` in your local `.env` before starting Compose. Run `npm ci` and `npm run dev` from `frontend/`, then open `http://127.0.0.1:5173`. Vite proxies API traffic locally. Restore `VERSE_ORIGIN=http://localhost:8000` to use the container's own web app on port 8000. For a static production build, run `npm run build` from `frontend/`. An editable Python checkout serves that build when `frontend/dist/` exists. The [theme stylesheet](frontend/src/theme.css) holds the provisional palette.

## Bible translations

| Translation | Availability |
| --- | --- |
| **ASV 1901** | The bundled public-domain edition provides clues and scoring references. [ASV provenance](src/verse_showdown/data/README.md) |
| **ESV** | After scoring, **Read at ESV.org** opens the corresponding passage wherever a reference is mapped. The link works without credentials. Eligible deployments can also enable inline text. [ESV reference decision](docs/adr/ADR-0015.md) |
| **Afrikaans 2020** | Planned for on-demand lookup once licensed access for the game is confirmed. [Afrikaans 2020 access decision](docs/adr/ADR-0007.md) |

### Enable inline ESV text

Crossway permits eligible noncommercial digital use under its API terms. The terms cover site-wide access fees, advertising, sponsorships, and whether the site encourages purchases, payments or donations. They also cover eligibility, attribution, request limits, and restrictions on AI use. Uses outside those terms require a separate license. [Crossway API terms and registration](https://www.esv.org/api/) · [Digital licensing proposal](https://crosswaygnp.formstack.com/forms/esv_digital_licensing_proposal)

1. Add your Crossway API key to `.env` as `VERSE_ESV_API_KEY`. Keep the key server-side.
2. Copy one complete approved notice from the copyright section of the [Crossway API terms](https://www.esv.org/api/) into `VERSE_ESV_COPYRIGHT_NOTICE` in `.env`. The app requires a notice when a key is set.
3. Run `docker compose up -d --build app`. Play a round, reveal the answer, and select **Show ESV text**.

The app requests one verse on demand, preserves Crossway's attribution, and displays the configured notice at `/esv-attribution`. If the lookup fails or reaches a request limit, the ESV.org passage link stays available.

## Development checks

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest --cov=verse_showdown --cov-report=term-missing
uv pip check
uv export --locked --no-emit-project --format requirements-txt --output-file .venv/audit-requirements.txt
uv run --locked pip-audit --strict --disable-pip --require-hashes -r .venv/audit-requirements.txt
```

API tests apply migrations to a temporary SQLite database by default. CI also supplies PostgreSQL and Redis. Set `TEST_DATABASE_URL` and `TEST_REDIS_URL` to disposable services to run that configuration locally. Dependabot version updates are configured for Python, Actions and container definitions. On GitHub, enable Dependabot alerts and security updates in the repository settings to activate those features.

The engine-selected hosted multiplayer mode and the universal solo scoreboard are planned for later releases.

## Research and decisions

- [Prototype rules](docs/prototype-logic.md)
- [Translation rights and language availability](docs/research/translation-rights.md)
- [Bible sections and canon profiles](docs/research/bible-sections.md)
- [Gameplay, scoring and ranking alternatives](docs/research/gameplay.md)
- [Multiplayer planning and parity](docs/research/multiplayer-parity.md)
- [Architecture decision records](docs/adr/README.md)

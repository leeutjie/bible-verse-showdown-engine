# bible-verse-showdown-api
An engine for playing a Bible verse game with your friends! 

## Run the playtest

The temporary browser UI offers five-round ASV solo practice, ESV references after the reveal, username/password accounts and optional OpenID Connect sign-in. Use Docker Compose from the repository root.

1. Copy `.env.example` to `.env` and set unique values for `POSTGRES_ADMIN_PASSWORD`, `POSTGRES_APP_PASSWORD` and `VERSE_SESSION_SECRET`. Generate a fresh hexadecimal value for each with `python -c "import secrets; print(secrets.token_hex(32))"`.
2. Run `docker compose up --build`. Compose starts PostgreSQL and Redis, applies Alembic migrations and starts the app.
3. Open [http://localhost:8000](http://localhost:8000). The API contract is at [http://localhost:8000/openapi.json](http://localhost:8000/openapi.json).

For OIDC, register an application with your provider. Add `VERSE_OIDC_ISSUER`, `VERSE_OIDC_CLIENT_ID` and `VERSE_OIDC_CLIENT_SECRET` to `.env` and register the exact callback `<VERSE_ORIGIN>/api/auth/sso/callback`. The provider needs to support OpenID Connect and authorization code with PKCE. The UI shows the sign-in button when all three settings are configured. Local accounts use usernames. Adding email verification, recovery and account linking would be separate work.

Compose binds the web application to loopback and keeps the database and Redis on an internal network. For a shared deployment, set `VERSE_ORIGIN` to the HTTPS origin and configure TLS and trusted proxy handling at the ingress. The app uses secure cookies for HTTPS origins. It rejects off-origin writes and does not trust proxy addresses by default. Configure only the specific ingress as a trusted proxy if client-IP rate limits need forwarded addresses.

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

Hosted multiplayer and the universal solo scoreboard are planned for later releases.

## Research and decisions

- [Prototype rules](docs/prototype-logic.md)
- [Translation rights and language availability](docs/research/translation-rights.md)
- [Bible sections and canon profiles](docs/research/bible-sections.md)
- [Gameplay, scoring and ranking alternatives](docs/research/gameplay.md)
- [Multiplayer planning and parity](docs/research/multiplayer-parity.md)
- [Architecture decision records](docs/adr/README.md)

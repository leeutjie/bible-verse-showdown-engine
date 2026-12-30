# Architecture decision records

| Record | Decision | Current status |
| --- | --- | --- |
| [ADR-0000](ADR-0000.md) | Keep an append-only decision history | Accepted |
| [ADR-0001](ADR-0001.md) | Keep the Python engine and FastAPI in one application project | Accepted in [ADR-0014](ADR-0014.md) |
| [ADR-0002](ADR-0002.md) | Pilot ESV rounds using ASV reference selection and live passage lookup | Superseded by [ADR-0015](ADR-0015.md) |
| [ADR-0003](ADR-0003.md) | Use Bible collections as round filters | Accepted |
| [ADR-0004](ADR-0004.md) | Fix the target before guesses open | Accepted |
| [ADR-0005](ADR-0005.md) | Playtest capped credit for related references | Accepted for playtesting in [ADR-0006](ADR-0006.md) |
| [ADR-0006](ADR-0006.md) | Adopt capped credit for the scoring playtest | Accepted |
| [ADR-0007](ADR-0007.md) | Use Afrikaans 2020 through licensed on-demand lookup | Accepted, pending licensed access |
| [ADR-0008](ADR-0008.md) | Use separate host and player devices | Accepted |
| [ADR-0009](ADR-0009.md) | Preserve prototype guess defaults | Superseded by [ADR-0011](ADR-0011.md) |
| [ADR-0010](ADR-0010.md) | Freeze the roster at opening and keep scores within a game | Accepted |
| [ADR-0011](ADR-0011.md) | Score only the reference parts the player supplies | Accepted |
| [ADR-0012](ADR-0012.md) | Support solo sessions and separate-device multiplayer | Accepted |
| [ADR-0013](ADR-0013.md) | Compare solo players using a volume-adjusted rank | Proposed |
| [ADR-0014](ADR-0014.md) | Scaffold FastAPI, PostgreSQL, Redis and the solo playtest | Accepted |
| [ADR-0015](ADR-0015.md) | Show ESV references after scoring an ASV round | Accepted |
| [ADR-0016](ADR-0016.md) | Add chapter-bounded verse hints to solo practice | Accepted |
| [ADR-0017](ADR-0017.md) | Allow short passwords at local signup | Accepted |
| [ADR-0018](ADR-0018.md) | Build the browser app with React, TypeScript and Vite | Accepted |
| [ADR-0019](ADR-0019.md) | Keep authentication and account lifecycle in FastAPI | Accepted |
| [ADR-0020](ADR-0020.md) | Reveal fuzzy matches after quote-round guesses lock | Accepted for playtesting |
| [ADR-0021](ADR-0021.md) | Use light and dark playtest palettes based on device preference | Palettes accepted for playtesting. Preference rules updated in [ADR-0022](ADR-0022.md). |
| [ADR-0022](ADR-0022.md) | Let players switch between light and dark mode | Accepted |
| [ADR-0023](ADR-0023.md) | Version the HTTP API and make it discoverable | Accepted |
| [ADR-0024](ADR-0024.md) | Prepare accounts and game records for the public playtest | Accepted |
| [ADR-0025](ADR-0025.md) | Host the playtest on a small server of its own | Accepted |

Use [ADR-0000](ADR-0000.md) for the naming, status and supersession rules. This index shows current status, including any later acceptance or supersession.

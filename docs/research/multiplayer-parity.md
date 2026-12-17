# Multiplayer planning and parity

The first release will use separate host and player devices. This note explains the roster decision and what to test when porting the prototype, including the new rule for partial references. [Prototype review](../prototype-logic.md#decisions-for-planning) · [Separate-device decision](../adr/ADR-0008.md) · [Partial-reference decision](../adr/ADR-0011.md)

## 3. Who is playing this round, and where do totals live?

The **room roster** is everyone who has joined the game. The **round roster** is everyone eligible to submit and receive a score for one round. The decision is when to copy the room roster into the round roster and what happens when somebody joins, leaves or reconnects.

Suppose Anna and Ben are in the room when the host opens guessing. Cara joins while guesses are open and Ben accidentally refreshes:

| Option | Result |
| --- | --- |
| Freeze the roster when guesses open | Anna and Ben play. Ben can reconnect as the same player. Cara sees the round as a spectator and can play the next one. |
| Freeze the roster at lock | Cara can join a clue the others have already been answering. If somebody leaves before lock, a separate rule decides what happens to their guess. |
| Keep the roster fixed for the session | All rounds have identical eligibility. Late arrivals wait for the next session. |

**First-release decision.** Freeze eligibility when guesses open, give each room participant a stable identity so a refresh preserves their guess, and let late arrivals join the next round. A disconnected player stays eligible until lock. If they had a valid submission, score it. If no guess was submitted, the round records a pass. [Roster and totals decision](../adr/ADR-0010.md)

The scoreboard part of this question is about **history and resets**. In the prototype, the host's browser stores player names, score totals, round counts and round scores. In the new game, compute standings from finalized round scores. A new hosted game starts fresh. Defer importing scores from the prototype. Room recovery after a server restart is a separate persistence decision.

## 4. What parity means

Parity means **the same input keeps the same observable behavior wherever we decided to preserve a rule**. It gives us concrete checks during the port and a way to distinguish an intentional rule change from an accidental regression. Reference normalization, player-visible hints, random selection, scoring and round flow are independently testable.

For example, the original browser showed `John 3:1` for `John 3` and awarded **885** against `John 3:16`. Under ADR-0011 the same entry stays `John 3` and earns no verse credit. It would earn **600** with the 300-point book and chapter weights under consideration. Against `John 3:1`, only a guess that actually supplies the verse is eligible for the exact-match score. This is an intentional change from the original browser and should have a regression test.

| Behavior | What to verify | Why |
| --- | --- | --- |
| Guess interpretation | `John` stays book-only, `John 3` stays chapter-only, and `Jude 5` resolves to `Jude 1:5`. The preview and the scored reference agree. A blank is a pass. An invalid nonblank guess reports a validation error. | Single-chapter shorthand stays familiar, while the app stops filling in omitted numbers. |
| Reference and search basics | Check familiar abbreviations, ambiguity, out-of-range numbers, exact lookup, unique search results and respect for section bounds. Record whether search uses ASV or a licensed provider. | Keep familiar behavior where chosen and document deliberate differences in retrieval and ranking. |
| Scoring | Capture the legacy browser score as a comparison fixture. Specify the expected points and reason for each new ruleset case, including exact alternates, curated parallels, boundary misses and numbered-book mix-ups. Use inputs that test rounding boundaries if reproducing a legacy formula. | Numeric scores can change by design while the same input still resolves to the same reference. |
| Target selection and reveal | A word search with multiple matches requires the host to choose before guessing. A random draw stays inside the scope. Player responses hide the target reference and other players' guesses during play. The reveal scores the committed target. | These are deliberate round-flow rules for separate devices. |
| Separate-device edge cases | Reconnect with a submitted guess, join after opening, submit as the host locks the round and repeat a reveal request. Define which submission counts at lock and verify that a repeated reveal counts points only once. | The original single-browser flow had no shared server to arbitrate these cases. |
| Random draw distribution | With a seeded draw, verify scope and replay behavior. Compare uniform-verse and book-first sampling separately once a draw policy is chosen. | Selecting a random verse within the right scope and selecting fairly across books are distinct questions. |

**Recommended verification baseline:** keep the existing JavaScript figures as documented reference cases. Test the agreed behavior and intentional changes directly in the Python engine and through the room API. A separately selectable legacy score or a second production implementation is only needed if we choose to run live A/B playtests. Keep the scope, edition and scoring ruleset version with each result so the same input can be reproduced.

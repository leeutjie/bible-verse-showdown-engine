# Verse Showdown prototype rules

This records the behavior of `../jfc/verse-showdown` at commit `197e0d6`. In the prototype, a host runs the game in one browser. `bible.js` contains the reusable corpus, reference, search and scoring functions. `app.js` handles clue selection, round transitions, players and the scoreboard. The game runs on a static site and stores scores in the host browser.

| Responsibility | Prototype source |
| --- | --- |
| Load the corpus and build verse and word-offset lookups | [`bible.js`](../../jfc/verse-showdown/bible.js#L50) |
| Parse and format references | [`bible.js`](../../jfc/verse-showdown/bible.js#L85) |
| Search, group translation matches, flag matching words and sample random verses | [`bible.js`](../../jfc/verse-showdown/bible.js#L193) |
| Calculate points for one guess | [`bible.js`](../../jfc/verse-showdown/bible.js#L343) |
| Manage the roster, persistence and scoreboard | [`app.js`](../../jfc/verse-showdown/app.js#L82) |
| Collect and lock guesses, pick the target and apply round scores | [`app.js`](../../jfc/verse-showdown/app.js#L432) |

## How a round works

| Stage | Observed behavior |
| --- | --- |
| Set up | The host adds players by name. Names are trimmed, internal whitespace is collapsed and duplicate names are rejected case-insensitively. The form limits names to 40 characters. |
| Start from words | The query becomes the clue. The game shows up to five unique candidate references as text snippets with match percentages. Matching words are highlighted, the other words are blurred, and the references and translation names are hidden. Candidate buttons are disabled. |
| Start from a reference | A single matching verse starts a round with the full text and translation name as the clue. The reference stays hidden. Chapter lookup works in the search helper, but the game rejects a reference search that returns multiple verses. |
| Start randomly | The game picks one of the four translations uniformly, then picks a verse uniformly from that translation within the selected testament. It shows the full text and translation name. |
| Enter guesses | Each player has a free-text field with a live hint showing the interpreted reference. The testament filter affects autocomplete, search and random selection. Guesses can name books from either testament. Changing the search abandons the challenge. A new challenge clears the guesses. |
| Lock guesses | At least one player is required. A nonblank invalid guess blocks the lock. A blank guess is allowed and earns zero. For a random round, reference round or word search with exactly one unique match, locking goes directly to the reveal. Otherwise the text is unblurred and the host picks one of the displayed candidates. |
| Reveal and continue | The game reveals the reference, translation and verse text, then ranks players by round score with a four-part breakdown. Each player captured at lock gets a score and a round played, even with a blank guess. The next round returns to search. |

The scoreboard ranks by cumulative points and displays each player's best score and rounded average. Ties stay in player order. `localStorage` key `verseShowdown.players` stores `{name, totalScore, roundsPlayed, roundScores}` per player. Removing a player removes their score history. Resetting scores retains the roster. Refreshing restores player records and drops the active round.

## Corpus, references and search

- The four bundled texts are KJV, WEB, ASV and YLT, in that order. Each file has 66 books and 31,102 verses. The four files have the same ordered book names and reference keys. A line has the format `Book chapter:verse<TAB>text`. The parser ignores lines outside that format, strips square brackets while keeping the enclosed words and measures verse-start offsets by counting whitespace-delimited words. The browser enables search once all four files have loaded.
- A reference uses a zero-based book index and one-based chapter and verse numbers. The Old Testament is the first 39 books. KJV is the reference for guess validation, display names, canonical order and scoring. Search validates a reference separately against each translation and groups on book index, chapter and verse. The bundled files align, which makes this grouping work.
- Reference parsing ignores case, normalizes whitespace, treats periods and commas as separators and accepts exact book names, explicit aliases and unambiguous prefixes. It recognizes Roman numerals and words such as `II` and `second` at the start of numbered book names. `jn 3 16`, `1 cor. 13.4` and `Jude 5` resolve to `John 3:16`, `1 Corinthians 13:4` and `Jude 1:5`. Unknown and ambiguous books and out-of-range numbers have separate errors in guess entry.
- Search treats a parsed reference with a chapter as a lookup. Out-of-range numbers for a recognized book and references outside the selected testament return errors. A book-only query normally falls through to keyword search, with single-chapter books as an exception. Unknown or ambiguous book names can also fall through to keyword search. For example, `ju 1` reports an ambiguous book in a guess field and runs a word search in the search box.
- Keyword search lowercases text, removes straight and curly apostrophes and splits on characters outside Unicode letters and numbers. It deduplicates the query words. A query word matches at the start of any word in the verse, so `love` matches `loved`. The score is `round(100 × matched distinct query words ÷ distinct query words)`. At least one query word must match. Phrase order and repeated occurrences carry no extra weight.
- Search scans every eligible verse in all four translations, groups by reference and uses the highest translation match percentage per reference. Tied reference groups follow KJV verse order. Tied translations follow the configured order, so an exact verse lookup displays KJV. The browser shows the best translation per group for the top five groups and keeps the full match count.

## Scoring

Each component is rounded separately using JavaScript `Math.round` and then summed for a maximum of 1,000. All distances are absolute. A blank guess yields four zeros and no word-distance value.

| Component | Rule |
| --- | --- |
| Book | The correct book earns 250. For book distance `d ≥ 1`, use `max(0, round(125 × (1 − (d − 1) / 8)))`. An adjacent book earns 125, and distance nine or greater earns zero. |
| Chapter | With the correct book and a supplied chapter, use `round(250 × (1 − chapter distance / number of chapters in the book))`. Otherwise award zero. |
| Verse | With the correct book and chapter and a supplied verse, use `round(250 × (1 − verse distance / number of verses in the chapter))`. Otherwise award zero. |
| Word distance | Use `round(250 × 0.5^(KJV word distance / 5000))` regardless of book or chapter match. Distance is the difference between KJV verse-start word offsets. The helper uses chapter 1 or verse 1 as the word-distance anchor for a missing component. |

The browser fills omitted chapters and verses with `1` before calling `scoreGuess`. The helper accepts partial references and withholds points for omitted components. Against `John 3:16`, entering `John` scores **670** in the game and **444** when the partial reference goes directly to the helper. Entering `John 3` similarly scores **885** in the game and **739** in the helper. A complete `John 3:17` guess scores **992** through either path. If we carry the rules over as played, the engine needs to apply the same defaults explicitly before scoring.

## Engine recommendation

**Start with Python.** The work is reference parsing, search over about 124,000 translation verses, deterministic scoring and round state. Python gives us a straightforward way to port the rules and write parity tests while we still expect gameplay changes. The main performance variable is the full-corpus keyword scan. Load the corpus once, measure representative searches and add a prefix index if search misses the agreed latency target. Revisit Rust if profiling still shows a bottleneck after indexing or if we decide the same engine must run as WebAssembly in the browser for offline play.

Keep the Python rules independent of HTTP, storage and frontend code. A thin JSON API, for example with FastAPI, would let Johannes choose Angular or Next.js independently. The engine should own guess validation and scoring. If we add multi-device play, it should also own lock, selection and reveal transitions so each UI receives the appropriate view of the round. The prototype's blur and hidden references are presentation rules. The browser already holds the full text and candidates locally.

## Decisions for planning

1. **Guess rules.** Score the reference parts the player supplies. Missing chapters and verses stay unspecified. A blank is a zero-point pass. [ADR-0011](adr/ADR-0011.md)
2. **Play mode.** Give the host and players separate devices, with the server owning the round. [ADR-0008](adr/ADR-0008.md)
3. **Roster and totals.** Freeze the roster when guesses open, preserve a player's identity on reconnect, and keep scores within the hosted game. [ADR-0010](adr/ADR-0010.md)
4. **Parity baseline.** Choose which observable behaviors become regression tests and which outputs change deliberately. Legacy scores use JavaScript half-up rounding for nonnegative values. Python's built-in `round` uses ties-to-even. [Parity examples and proposed checks](research/multiplayer-parity.md#4-what-parity-means)

## Verification

All 11 existing `verse-showdown/tests/bible.test.cjs` tests passed. A local check compared the ordered reference keys across all four corpora and executed the browser's guess interpretation function in Node to confirm the partial-guess scores above. Round transitions and persistence were traced from source. The full browser flow was outside those runtime checks.

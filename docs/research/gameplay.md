# Gameplay, scoring and ranking research

The prototype is a host-led party game. The host presents a clue, everyone guesses a reference, the host may select the target after answers lock, and the browser adds each score to a running total. [Prototype behavior and formulas](../prototype-logic.md)

There are three independent uses of ranking. **Clue retrieval** orders verses matching a search. **Guess scoring** compares one submitted reference to the target. **Standings** compare players across one or more rounds. A percentage in one role does not carry over to the other two.

## Round structure

| Prototype choice | Strength | Weakness |
| --- | --- | --- |
| Host searches by words or reference, or draws randomly | Works for prepared questions, spontaneous play and study. Reference and random rounds give everyone a clear target. | A host who selected or saw the target has an information advantage. Unfiltered random draws include short or generic clues and favor longer books by number of verses. |
| Word clues show five ranked candidates with matching text highlighted | Helps a host find a half-remembered verse. Partial wording helps beginners. | Common words dominate the list. Search tie-breaking favors early books. Candidates and full text are present in the browser even while blurred. On the shared screen, typed guesses and their parsed hints can also be seen. |
| Host chooses a search result after guesses lock | Gives a facilitator freedom to resolve ambiguity during a casual lookup. | The scored target is mutable after players commit, even without intentional bias. Near-identical passages and parallel accounts can turn a plausible guess into a low score. |
| Lock all answers together, then show a breakdown | A clean reveal moment with feedback that can teach book order and reference structure. A blank keeps a stalled round moving. | A shared lock leaves timing to the host. One invalid input blocks everyone. Filling missing parts with `1` changes the semantics of a partial answer. Roster changes after lock can diverge from the locked player record snapshot. |
| Running totals across repeated rounds | Easy to explain and motivating with a fixed roster. | Late joiners and skipped rounds distort totals. A free-text single-device flow can slow down a large group. |

### Round alternatives

| Alternative | Where it fits | Trade-off |
| --- | --- | --- |
| Host preselects and commits a verse before guesses | Standard hosted round and curated quizzes. | The host should facilitate or use a separate role when competing. Detect unclear or near-duplicate clues before the round starts. |
| Engine commits a seeded random target | Competitive rooms, daily challenges, reproducible testing. | A uniform draw per verse favors long books. Uniform per book favors verses in short books. Balanced section/book rotation with an eligible length range gives better coverage and changes the odds. |
| Fixed question deck | Teaching, events and competitive rounds of comparable difficulty. | Requires curation. A published daily deck can be looked up or spoiled. |
| Fixed acceptable set | Fair handling of genuine parallels, repeated wording or mapped edition differences. | The set must be frozen before play. Best-match scoring across an overly broad set reduces difficulty. A valid mapping across editions and two distinct acceptable passages are separate cases. |
| Strict single target with an ambiguity check | A consistent ranked ruleset. | Some useful clues will be filtered out or need more context. Define how the host flags an unresolved ambiguity, such as voiding or replaying the round. |
| Collaborative lookup with post-lock selection | Preserves the open-ended learning and search experience. | Keep it casual, with an explicit ability to skip scoring a round. |
| Progressive hints or staged book → chapter → verse | Helps mixed-knowledge groups and teaches the reference hierarchy. | Hint penalties, separate stage results or ranked divisions need to be explicit so players have comparable conditions. |
| Multiple choice or drag-to-position | Accessible introductory mode or fast group play. | Chance baseline is high and depends on distractor quality. It measures recognition with prompts. |
| Simultaneous private submissions, with everyone-ready or deadline lock | Best fit for fair multi-device competition. | Requires server-owned state, reconnect handling and clear rules for blank, invalid and late guesses. Speed bonuses amplify latency and accessibility differences. |
| Turn-taking, teams or asynchronous daily play | Single-device groups, teaching, or players who are rarely online together. | Turn order can leak information. Teams and asynchronous play need their own standings rules. |

**First playtest candidate** is a host-selected or engine-drawn target fixed before guesses, one disclosed section and one display edition per round. Accept book-only and chapter-only guesses deliberately, treat blank as a pass, and freeze the player roster for the round. Start with accuracy scoring and let the host advance or use a deadline. Playtest the legacy post-lock picker as a separate casual mode. For online play send only the fields the player should know at that stage.

With a uniform verse draw from the prototype's KJV corpus, Psalms supplies 2,461 of 31,102 verses. Blindly picking Psalms gets the book right about 7.9% of the time. Uniform book-first sampling across all 66 books gives each book about 1.5% of the draws and increases the exposure of each verse in a short book. Compare both approaches within the selected scope. The prototype's nearby-book and word-distance points can still reward blind guesses near likely targets when the book is wrong. Calibrate the draw policy and scoring independently.

## Clue search ranking

The prototype's percentage is distinct query-word prefix coverage. It is an understandable explanation of why a word was highlighted. Each query word has the same weight, word order has no effect, and a match can win on a very common prefix. Taking the highest score across translations also favors references that have more eligible wordings. When candidate scores tie, canonical order gives stable results, but it is a poor relevance tie-break. With the bundled texts, a one-word query for `the` produces the first five Genesis references at the top under this rule. [Search implementation](../../../jfc/verse-showdown/bible.js#L234)

| Search alternative | Strength and trade-off |
| --- | --- |
| Exact reference lookup | Fast and predictable. Route explicit references here and explain invalid or ambiguous input. |
| Legacy prefix coverage | Provides a known parity baseline and useful highlighting. Prefer it for recall over relevance. |
| Exact phrase first, then proximity and distinctive terms | Preserves the user's likely quotation and provides an interpretable fallback. It can miss paraphrases. |
| TF-IDF or BM25 | Rarer words contribute more. Compare scoring across translations carefully and retain filter and highlighting behavior. SQLite FTS5 offers BM25, prefix and phrase search once measured demand warrants indexing. [SQLite FTS5](https://www.sqlite.org/fts5.html) |
| Fuzzy spelling, n-grams, stemming or synonyms | Help with misspellings, morphology and wording variants. Use language-aware settings and reserve fuzzy lookup for lower-confidence matches. |
| Semantic retrieval or hybrid lexical + semantic ranking | Helps when the host remembers an idea. Can surface unrelated wording and changes infrastructure and edition-rights requirements if text goes to an external service. |
| Corpus or edition-aware reranking | Deduplicate verified parallel editions by reference, label the display edition, and favor phrase match or rare terms over canonical order. Calibrate against a set of real queries. |

Keep the prototype's search as a baseline. For a second pass, test exact reference and exact phrase first, then lexical relevance with deterministic ties. Measure top-five success, search latency and common-prefix behavior using remembered quotations, short keywords, misspellings and multilingual queries. Use display text faithfully and derive language-specific search tokens internally where permitted. [Unicode text segmentation](https://unicode.org/reports/tr29/)

## Per-guess score and closeness

The current 1,000-point rule sums equally weighted book, chapter, verse and KJV word-distance components. It gives feedback at several levels and rewards knowledgeable partial guesses. But it combines two notions of closeness, **correct location within the reference hierarchy** and **physical proximity in canon order**. Chapter and verse awards turn off at boundaries while the word term still credits nearby text. Book distance and word distance can both reward the same proximity, while translation word lengths, book order and 5,000-word decay are arbitrary for other editions. Within a book or chapter, normalized distances make the same numeric miss worth more in longer books or chapters. Integer rounding also allows ties among different distances.

These examples were recalculated from the checked-out KJV corpus and the JavaScript formulas, with each component rounded individually. “Verses away” counts positions in canonical order.

| Target | Guess | Verses away | Prototype points |
| --- | --- | ---: | ---: |
| John 3:36 | John 4:1 | 1 | 737 |
| John 3:36 | John 3:34 | 2 | 985 |
| John 21:25 | Acts 1:1 | 1 | 374 |
| John 21:25 | John 3:16 | 787 | 309 |
| Psalm 119:100 | Psalm 119:101 | 1 | 999 |
| Psalm 117:1 | Psalm 117:2 | 1 | 875 |
| John 3:16 | John 3:17 | 1 | 992 |

Two opposite effects can be desirable depending on the goal. Knowing the correct chapter can outrank an adjacent verse across a chapter boundary. A wrong book immediately beside the answer can outrank a far-off guess in the correct book. Players should be told which rule is rewarded. A book-only guess should also have explicit semantics. For `John 3:16`, `John 3` scores 885 through the browser's default-to-verse-1 rule and 739 if sent to the scoring helper as a partial reference.

### Scoring and distance alternatives

These are the practical families for this game. Weights, decay curves and tie rules can be combined, so the parameter space is open-ended.

| Family | Variant to test | Trade-off |
| --- | --- | --- |
| Exact only | Exact reference earns 1,000. All other guesses earn zero. | Clearest competition rule with little feedback or reward for near misses. |
| Fixed hierarchy | Exact book +300, exact chapter in that book +300, exact verse in that chapter +400. Omitted parts earn only the confirmed tiers. | Transparent and portable across translations. All wrong verses in the right chapter score the same, and sharp boundaries are intentional. |
| Legacy / weighted hierarchy | Keep the active browser policy for parity, use the helper's explicit partial policy, or test the neighboring Seek & Find prototype's 400/300/300 book/chapter/verse rule with nearby-book credit. | Different weights preserve graded learning feedback. Length normalization and some boundary effects remain. [Seek & Find score code](../../../jfc/seek-and-find/bible.js#L416) |
| Absolute canonical verse distance | Compute the number of verse steps between two mapped references. Use fixed bands, capped linear decay, exponential half-life or inverse distance. Reserve 1,000 for exact matches. | Adjacency behaves consistently across chapter boundaries with a versioned reference grid. An adjacent wrong book can still beat a far guess in the correct book. |
| Chapter or book positional distance | Convert chapter starts or book positions to an ordered index. Apply bands or decay. | Fits beginner modes that ask only for a book or chapter. Within-book detail and book size are lost at these levels. |
| Word distance | Keep the KJV offsets or use a pinned corpus and language-specific segmentation. | Familiar prototype behavior. Word counts depend on translation, punctuation and segmentation, so a score is tied to the corpus version. |
| Hybrid hierarchy and distance | Reserve exact score, then award exact book/chapter points plus a small, capped verse-distance bonus. For example, use a bonus below the smallest tier or use distance solely to break round-score ties. | Allows useful near-miss feedback while preserving a clear instructional priority. Pick the weights and scope explicitly and test boundaries. |
| Tree distance or ordinal rubric | Evaluate how far a guess moves in a canon → book → chapter → verse tree, or return exact / right chapter / right book / other. | Predictable categorical results. Adding cross-book ordering or chapter distance needs another explicit rule. |
| Partial reference as interval | Map a book or chapter guess to a range and score the nearest in-range position, with a specificity cap or fixed tier. | Handles omissions without silently guessing verse 1. A broad range can dominate unless the cap reflects lost precision. |
| Acceptable-set or range score | Use the best score against precommitted acceptable references or an identified target range. | Solves repeated wording, parallel accounts and passage clues. A large set makes a round easier and should be disclosed in the ruleset. |
| Scope-relative or percentile distance | Normalize against the eligible pool, or report the fraction of eligible guesses that would have been farther away. | More useful for comparing differently sized pools. Rank depends on the selected candidate distribution, especially with disconnected sections. |
| Chance-corrected score | Estimate a simple baseline from random guesses or multiple-choice distractors and adjust per mode. | Helps compare different scopes or closed sets. Baselines can be gamed and are harder to explain. |
| Confidence or wager | Score declared probabilities with a proper scoring rule such as Brier or log score, or use a casual risk/reward wager. | Rewards calibrated certainty with a proper rule, or creates a separate strategy game with wagers. Requires UI and rules for uncertainty. |
| Time- or hint-adjusted score | Apply a published hint penalty, track clean solves separately, or use response time for opt-in speed rounds. | Differentiates difficulty or speed. Timing should account for connection and accessibility, and can change the skill being measured. |
| Round-relative closeness | Give the closest player the win or award rank points to everyone. | Useful for parties when an unfamiliar clue stumps the room. Results depend on who else played and can reward a poor guess. |

**Recommendation for testing** is to keep prototype parity as a labeled baseline, test fixed hierarchy as the simplest transparent rule, and compare it with a capped verse-distance hybrid. Show canonical verses away as separate feedback during comparison. Keep KJV word distance in the legacy policy. Record each scoring policy's ID, version, weights, rounding and reference grid with results. Check the score bounds, exact-match behavior, chapter and book boundaries, partials, accepted parallels, missing verses, translated numbering and tie behavior. Simulate random, common-verse, center-book and partial-guess strategies before interpreting scores as skill. Collect playtest feedback on whether a higher score feels deserved.

### Chapter-relative verse credit

[ADR-0011](../adr/ADR-0011.md) preserves omitted reference parts. A player can submit a book or chapter and earn its tier, and a verse must be supplied for an exact match or a distance bonus. A supplied verse that falls outside the proposed tolerance gets zero verse-distance points and can still earn the correct book or chapter points.

One playtest option is to adjust the tolerance within the target chapter and taper the bonus at boundaries. Start with the 300-point book and chapter tiers and 1,000 for an exact answer. Use these proposed rules for other complete guesses:

| Where the guess lands | Proposed verse-distance credit |
| --- | --- |
| In the correct chapter | Use a window of one fifth of the target chapter's verse count rounded up, with a minimum of two verse steps and a maximum of 25. Start at 200 points one verse away and decay to zero beyond that window. For integer distance `d` within window `w`, calculate `round(200 × (w − d + 1) / w)`. |
| Across a chapter boundary in the correct book | Award 150 at one verse step or 75 at two steps, plus the correct-book tier. The guess does not earn chapter credit. |
| Across a book boundary | Use the accepted 100-point boundary bonus for a qualifying miss within two steps. The independent parallel and numbered-book rules still apply. Award only the highest qualifying wrong-book bonus. [Playtest decision](../adr/ADR-0006.md) |

In the prototype's ASV corpus, Psalm 119 has 176 verses and Jude has a single chapter of 25 verses. A miss of 15 verses within Psalm 119 earns 88 verse-distance points under this option. The same miss within Jude earns zero. The fixed cap keeps long chapters from granting verse credit for a miss of dozens of verses. Measure distance on the versioned canonical reference grid so a scope filter does not shorten the recorded distance.

Compare this with fixed distance bands. Fixed bands are easier to explain and treat the same absolute miss consistently. The chapter-relative option rewards knowing roughly where in a long chapter the clue appears and adds more calculation at reveal. Test whether players find the difference fair, especially for short chapters, and whether deliberately entering a verse improves the experience. The tolerance and weights are proposals.

## Player standings

The prototype sorts each round by points and the session by raw totals, with input order resolving the visual ordering of equal scores. It shows the best result and a rounded average as context. A raw total works well with a fixed number of comparable rounds and a stable roster. It rewards attendance when participation differs, mixes difficulty across modes and presents a tie as distinct rank positions.

| Standing alternative | Benefit and trade-off |
| --- | --- |
| Total points with shared ranks | Easy to understand for fixed-round sessions. Use competition ranks (1, 1, 3) or dense ranks (1, 1, 2), and choose stable display order within a tie. Unequal participation still favors attendance. |
| Mean or median with a minimum round count | Mean supports late joiners. Median resists outliers. Both can be gamed by selective participation without a minimum and an explicit pass policy. |
| Best N, top score, streak or exact-hit rate | Rewards a peak, consistency, or precision. Multiple attempts and easy modes can raise outcomes, so fix the opportunity window or pool. |
| Round wins, placement points or head-to-head | Rewards relative performance when round difficulties vary. A close group and a wide score gap can produce identical placement points. |
| Standardized scores or percentiles | Compares across calibrated events or presets. Small rooms and mixtures of play modes provide weak baselines. |
| Elo, Glicko or TrueSkill | Maintains a competitive rating across recurring opponents. Glicko tracks rating uncertainty, and TrueSkill is designed to handle multiplayer or team outcomes. Requires comparable matches and enough participation. [Glicko paper](https://www.glicko.net/glicko/glicko.pdf) · [TrueSkill paper](https://www.microsoft.com/en-us/research/wp-content/uploads/2007/01/NIPS2006_0688.pdf) |
| Solo mastery and personal bests | Supports a learning game with per-section accuracy, practice streaks or a rolling history. Fits private progress more directly than a public skill ladder. |

**Recommendation for testing** is shared ties and total points within a fixed session, accompanied by exact hits, rounds played and average. Keep competition across sessions within compatible canon/section, scoring version and hint settings until there is evidence to calibrate them together. A playtest should include late joins, passes, resets, tied scores and players leaving mid-round.

The hosted multiplayer standings remain game-scoped. Solo play has a universal scoreboard across sessions, with overall and volume-adjusted ranks. [Play modes](../adr/ADR-0012.md) · [Solo ranking proposal](../adr/ADR-0013.md)

## Boundaries for a Python engine

Keep reference resolution, clue retrieval, target selection, per-guess scoring and standings independently callable. A rule can be a small function until there are multiple implementations in real use. Inject a random source for tests. Treat the selected target, eligible guesses and scoring policy as round data and test round transitions with an in-memory state. Preserve the original examples as regression fixtures and give each intentional gameplay change its own ADR. The transport layer can later project the public clue, host tools and reveal results from this state.

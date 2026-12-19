"""Deterministic text matching against the bundled ASV corpus."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from math import sqrt

from .engine import Corpus, Reference

MAX_QUOTE_LENGTH = 500
MATCH_LIMIT = 50
FUZZY_LIMIT = 64
MIN_FUZZY_SCORE = 72
WORDS = re.compile(r"[^\W_]+")


def words(text: str) -> list[str]:
    """Ignore case, spacing, punctuation and internal apostrophes in a quote."""
    return WORDS.findall(text.casefold().replace("\u2019", "").replace("'", ""))


def pairs(word: str) -> set[str]:
    """Return the character pairs used to retrieve plausible spelling variants."""
    return {word[index : index + 2] for index in range(len(word) - 1)}


@dataclass(frozen=True)
class QuoteMatch:
    start: Reference
    end: Reference
    text: str
    score: int
    whole_passage: bool = False

    def record(self) -> dict:
        """Serialize the public candidate and its private scoring anchor."""
        reference = str(self.start)
        if self.start != self.end:
            last = self.end.verse
            if self.end.chapter != self.start.chapter:
                last = f"{self.end.chapter}:{last}"
            reference = f"{reference}\u2013{last}"
        return {
            "reference": reference,
            "text": self.text,
            "score": self.score,
            "anchor": str(self.start),
        }


class QuoteSearch:
    def __init__(self, corpus: Corpus):
        """Index verse text and token postings for exact and fuzzy quote retrieval."""
        self.corpus = corpus
        self.verses = tuple(corpus.text)
        self.tokens = [words(text) for text in corpus.text.values()]
        self.normalized = [" ".join(tokens) for tokens in self.tokens]
        self.postings: dict[str, list[int]] = defaultdict(list)
        for index, tokens in enumerate(self.tokens):
            for word in set(tokens):
                self.postings[word].append(index)
        self.spellings: dict[str, set[str]] = defaultdict(set)
        for word in self.postings:
            if len(word) >= 4:
                for pair in pairs(word):
                    self.spellings[pair].add(word)

    def exact_matches(self, query: str) -> list[QuoteMatch]:
        """Find literal phrases inside a verse or across two adjacent verses in a book."""
        needle = f" {query} "
        matches = []
        for index, reference in enumerate(self.verses):
            current = self.normalized[index]
            if needle in f" {current} ":
                matches.append(
                    QuoteMatch(
                        reference, reference, self.corpus.text[reference], 100, query == current
                    )
                )
            if index + 1 >= len(self.verses):
                continue
            following = self.verses[index + 1]
            if reference.book != following.book:
                continue
            next_text = self.normalized[index + 1]
            stitched = f"{current} {next_text}"
            # Search only start positions capable of matching words on both sides of the boundary.
            boundary = len(current) + 1
            start = f" {stitched} ".find(needle, max(0, boundary - len(query)))
            if 0 <= start < boundary < start + len(needle) - 1:
                passage = f"{self.corpus.text[reference]} {self.corpus.text[following]}"
                matches.append(QuoteMatch(reference, following, passage, 100, query == stitched))
        return matches

    def near_words(self, word: str) -> list[str]:
        """Find a few spelling variants for an unrecognized quote word."""
        if len(word) < 4:
            return []
        shared = Counter(
            candidate for pair in pairs(word) for candidate in self.spellings.get(pair, ())
        )
        candidates = sorted(shared, key=lambda candidate: (-shared[candidate], candidate))[:24]
        matches = []
        for candidate in candidates:
            ratio = SequenceMatcher(None, word, candidate).ratio()
            if ratio >= 0.72:
                matches.append((ratio, candidate))
        return [
            candidate for _, candidate in sorted(matches, key=lambda item: (-item[0], item[1]))[:3]
        ]

    def candidate_verses(self, query: list[str]) -> list[int]:
        """Shortlist verses using exact and approximate token overlap weighted by rarity."""
        weights: Counter[int] = Counter()
        unknown = 0
        for word in dict.fromkeys(query):
            postings = self.postings.get(word)
            if postings:
                weight = 1 / sqrt(len(postings))
                for index in postings:
                    weights[index] += weight
            elif unknown < 6:
                unknown += 1
                weighted_variants: dict[int, float] = {}
                for variant in self.near_words(word):
                    postings = self.postings[variant]
                    weight = 0.5 / sqrt(len(postings))
                    for index in postings:
                        weighted_variants[index] = max(weight, weighted_variants.get(index, 0))
                weights.update(weighted_variants)
        return sorted(weights, key=lambda index: (-weights[index], index))[:FUZZY_LIMIT]

    def match(self, value: str) -> list[dict]:
        """Rank plausible source passages and return a stable order on ties."""
        tokens = words(value)
        if len(tokens) < 2:
            raise ValueError("Enter at least two words from a verse.")
        query = " ".join(tokens)
        matches = self.exact_matches(query)
        if len(matches) > MATCH_LIMIT:
            raise ValueError("This quote matches too many passages. Add more words from the verse.")
        if len(query) >= 8:
            exact = {match.start for match in matches}
            for index in self.candidate_verses(tokens):
                reference = self.verses[index]
                if reference in exact:
                    continue
                score = phrase_similarity(query, len(tokens), self.tokens[index])
                if score >= MIN_FUZZY_SCORE:
                    matches.append(
                        QuoteMatch(reference, reference, self.corpus.text[reference], score)
                    )
                    if len(matches) > MATCH_LIMIT:
                        raise ValueError(
                            "This quote matches too many passages. Add more words from the verse."
                        )
        matches.sort(
            key=lambda match: (
                -match.score,
                match.start != match.end,
                not match.whole_passage,
                self.corpus.order[match.start],
            )
        )
        return [match.record() for match in matches]


def phrase_similarity(query: str, size: int, tokens: list[str]) -> int:
    """Compare a quote with verse spans allowing one added or missing word."""
    matcher = SequenceMatcher(None, query, autojunk=False)
    best = 0.0
    for width in range(max(1, size - 1), size + 2):
        for offset in range(max(1, len(tokens) - width + 1)):
            matcher.set_seq2(" ".join(tokens[offset : offset + width]))
            if matcher.quick_ratio() > max(best, (MIN_FUZZY_SCORE - 0.5) / 100):
                best = max(best, matcher.ratio())
    return min(99, round(best * 100))


@lru_cache(maxsize=1)
def quote_search(corpus: Corpus) -> QuoteSearch:
    """Reuse the match index for the application's immutable corpus."""
    return QuoteSearch(corpus)

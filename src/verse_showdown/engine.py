import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

RULESET = "asv-playtest-2"
MAX_CLUE_VERSES = 10
MAX_HINT_STEPS = 2
HINT_PENALTY = 100
PARALLEL_RANGES = ((("Matthew", 13, 3, 9), ("Mark", 4, 3, 9), ("Luke", 8, 5, 8)),)


@dataclass(frozen=True)
class Reference:
    book: str
    chapter: int | None = None
    verse: int | None = None

    def __str__(self) -> str:
        """Format a book, chapter, or verse reference.

        Returns:
            The canonical book name with whichever chapter and verse were supplied.
        """
        if self.chapter is None:
            return self.book
        chapter = f"{self.book} {self.chapter}"
        return chapter if self.verse is None else f"{chapter}:{self.verse}"


@dataclass(frozen=True)
class Points:
    book: int = 0
    chapter: int = 0
    verse: int = 0
    related: int = 0
    reason: str | None = None

    @property
    def total(self) -> int:
        """Add the scoring components for a guess.

        Returns:
            The score before any hint penalty.
        """
        return self.book + self.chapter + self.verse + self.related


class Corpus:
    section_labels: ClassVar[dict[str, str]] = {
        "all": "Whole Bible",
        "old": "Old Testament",
        "new": "New Testament",
        "torah": "Torah",
        "history": "Historical Books",
        "poetry": "Poetry and Wisdom",
        "wisdom": "Wisdom Literature",
        "major-prophets": "Major Prophets",
        "minor-prophets": "Minor Prophets",
        "gospels": "Gospels",
        "acts": "Acts",
        "pauline": "Pauline Letters",
        "hebrews": "Hebrews",
        "general-letters": "General Letters",
        "revelation": "Revelation",
    }
    numbered_pairs: ClassVar[set[frozenset[str]]] = {
        frozenset((f"1 {book}", f"2 {book}"))
        for book in (
            "Samuel",
            "Kings",
            "Chronicles",
            "Corinthians",
            "Thessalonians",
            "Timothy",
            "Peter",
        )
    }

    def __init__(self, path: Path):
        """Load an ASV text file and index verses in canonical order.

        Args:
            path: Path to the two-header, tab-separated verse file.

        Raises:
            OSError: If the corpus file cannot be read.
            ValueError: If a verse record is malformed or a reference is duplicated.
        """
        self.text: dict[Reference, str] = {}
        self.by_book: dict[str, list[Reference]] = {}
        self.chapters: dict[tuple[str, int], list[Reference]] = {}
        for line in path.read_text(encoding="utf-8-sig").splitlines()[2:]:
            reference, verse_text = line.split("\t", maxsplit=1)
            book, chapter_verse = reference.rsplit(" ", maxsplit=1)
            chapter, verse = map(int, chapter_verse.split(":"))
            key = Reference(book, chapter, verse)
            if key in self.text:
                raise ValueError(f"Duplicate corpus reference: {key}")
            self.text[key] = verse_text
            self.by_book.setdefault(book, []).append(key)
            self.chapters.setdefault((book, chapter), []).append(key)
        self.order = {reference: index for index, reference in enumerate(self.text)}
        self.by_text: dict[str, list[Reference]] = {}
        for reference, text in self.text.items():
            self.by_text.setdefault(text, []).append(reference)
        books = tuple(self.by_book)
        self.sections = {
            "all": books,
            "old": books[:39],
            "new": books[39:],
            "torah": books[:5],
            "history": books[5:17],
            "poetry": books[17:22],
            "wisdom": ("Job", "Proverbs", "Ecclesiastes"),
            "major-prophets": books[22:27],
            "minor-prophets": books[27:39],
            "gospels": books[39:43],
            "acts": books[43:44],
            "pauline": books[44:57],
            "hebrews": books[57:58],
            "general-letters": books[58:65],
            "revelation": books[65:],
        }
        self.names = {book.lower(): book for book in self.by_book}
        self.names.update({"psalms": "Psalm", "jn": "John", "song of songs": "Song of Solomon"})

    def parse(self, text: str) -> Reference | None:
        """Resolve a guess without filling in omitted reference parts.

        Args:
            text: Book name, chapter, full reference, or accepted shorthand.

        Returns:
            The canonical reference, or None for a blank guess.

        Raises:
            ValueError: If the reference is malformed, ambiguous, or absent from the corpus.
        """
        cleaned = " ".join(text.lower().replace(".", " ").replace(",", " ").split())
        if not cleaned:
            return None
        cleaned = re.sub(
            r"^(iii|ii|i|third|second|first)\s+",
            lambda m: (
                {"i": "1", "ii": "2", "iii": "3", "first": "1", "second": "2", "third": "3"}[m[1]]
                + " "
            ),
            cleaned,
        )
        match = re.fullmatch(
            r"([1-3]?\s*[a-z]+(?:\s+[a-z]+)*?)\s*(?:(\d+)(?:[: ]\s*(\d+))?)?", cleaned
        )
        if not match:
            raise ValueError("Enter a book, chapter, or reference such as John 3:16.")
        name, chapter, verse = match.groups()
        name = re.sub(r"^([1-3])(?=[a-z])", r"\1 ", name)
        book = self.names.get(name)
        if book is None:
            choices = {
                canonical for alias, canonical in self.names.items() if alias.startswith(name)
            }
            if len(choices) != 1:
                raise ValueError("Enter an unambiguous Bible book name.")
            book = choices.pop()
        if chapter is None:
            return Reference(book)
        if verse is None and self.by_book[book][-1].chapter == 1:
            chapter, verse = "1", chapter
        chapter_number = int(chapter)
        if (book, chapter_number) not in self.chapters:
            raise ValueError("That chapter is outside the book.")
        reference = Reference(book, chapter_number, int(verse) if verse is not None else None)
        if verse is not None and reference not in self.text:
            raise ValueError("That verse is outside the chapter or absent from this edition.")
        return reference

    def clue_verses(self, target: Reference, limit: int, step: int) -> list[Reference]:
        """Expand a target into a contiguous clue within its chapter.

        Args:
            target: Complete reference to a verse in the corpus.
            limit: Maximum number of verses requested for the clue.
            step: Number of hints used, with zero returning the target alone.

        Returns:
            The target and neighboring verses in canonical order.
        """
        chapter = self.chapters[(target.book, target.chapter)]
        size = min(len(chapter), limit, MAX_CLUE_VERSES, 1 + 4 * step)
        position = chapter.index(target)
        start = min(max(0, position - (size - 1) // 2), len(chapter) - size)
        return chapter[start : start + size]

    def draw(self, section: str, count: int, rng: random.Random) -> list[str]:
        """Draw distinct verses by choosing a book and then a verse.

        Args:
            section: Identifier of the eligible collection of books.
            count: Number of verses to draw, within the size of the collection.
            rng: Random generator used to choose books and verses.

        Returns:
            Formatted verse references in draw order.

        Raises:
            ValueError: If the section is unknown.
        """
        if section not in self.sections:
            raise ValueError("Choose a valid Bible section.")
        candidates = {book: list(self.by_book[book]) for book in self.sections[section]}
        result = []
        for _ in range(count):
            book = rng.choice(tuple(candidates))
            verses = candidates[book]
            result.append(str(verses.pop(rng.randrange(len(verses)))))
            if not verses:
                del candidates[book]
        return result

    def score(
        self,
        target: Reference,
        guess: Reference | None,
        section: str,
        *,
        allow_identical_text: bool = True,
    ) -> Points:
        """Score a guess against the committed target before hint deductions.

        Args:
            target: Complete reference to the answer.
            guess: Valid full or partial reference, or None for a pass.
            section: Collection that determines eligibility for alternate answers and
                related-book credit.
            allow_identical_text: Whether verses with identical text earn exact credit.

        Returns:
            The book, chapter, verse, and related-passage points.
        """
        if guess is None:
            return Points(reason="Pass")
        if guess == target or (
            allow_identical_text
            and guess.verse is not None
            and guess.book in self.sections[section]
            and guess in self.by_text[self.text[target]]
        ):
            return Points(book=300, chapter=300, verse=400, reason="Exact reference")
        distance = abs(self.order[guess] - self.order[target]) if guess.verse is not None else None
        if guess.book != target.book:
            if guess.book not in self.sections[section]:
                return Points()
            if guess.verse is not None and any(
                in_ranges(target, passages) and in_ranges(guess, passages)
                for passages in PARALLEL_RANGES
            ):
                return Points(related=150, reason="Curated parallel passage")
            if distance is not None and distance <= 2:
                return Points(related=100, reason="Close across a book boundary")
            if frozenset((guess.book, target.book)) in self.numbered_pairs:
                return Points(related=50, reason="Related numbered book")
            return Points()
        if guess.chapter != target.chapter:
            bonus = {1: 150, 2: 75}.get(distance, 0) if distance is not None else 0
            return Points(book=300, verse=bonus)
        if distance is None:
            return Points(book=300, chapter=300)
        chapter_length = len(self.chapters[(target.book, target.chapter)])
        window = min(25, max(2, (chapter_length + 4) // 5))
        bonus = (200 * (window - distance + 1) + window // 2) // window if distance <= window else 0
        return Points(book=300, chapter=300, verse=bonus)


def in_ranges(reference: Reference, passages: tuple[tuple[str, int, int, int], ...]) -> bool:
    """Check whether a complete reference falls inside any passage range.

    Args:
        reference: Reference to check.
        passages: Inclusive ranges as book, chapter, first verse, and last verse.

    Returns:
        True if the reference supplies a verse inside one of the ranges.
    """
    return reference.verse is not None and any(
        reference.book == book and reference.chapter == chapter and first <= reference.verse <= last
        for book, chapter, first, last in passages
    )

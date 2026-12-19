from pathlib import Path
from random import Random

import pytest

from verse_showdown.engine import Corpus


@pytest.fixture(scope="module")
def bible() -> Corpus:
    """Load the bundled ASV corpus once for the engine tests.

    Returns:
        The reference and verse indexes used by the tests.
    """
    return Corpus(Path("src/verse_showdown/data/asv.txt"))


def test_corpus_and_draw_scope(bible):
    """Verify the corpus size and that seeded draws stay within scope without repeats."""
    assert len(bible.text) == 31_102
    assert len(bible.by_book) == 66
    draws = bible.draw("gospels", 30, Random(5))  # noqa: S311 - deterministic test
    assert {bible.parse(value).book for value in draws} == {
        "Matthew",
        "Mark",
        "Luke",
        "John",
    }
    assert len(set(draws)) == 30


@pytest.mark.parametrize(
    ("target", "limit", "step", "first", "last"),
    [
        ("John 3:16", 10, 2, 12, 20),
        ("John 3:36", 10, 1, 32, 36),
        ("John 3:1", 4, 1, 1, 4),
        ("Psalm 117:2", 10, 2, 1, 2),
    ],
)
def test_context_stays_in_chapter(bible, target, limit, step, first, last):
    """Verify hint expansion respects both chapter boundaries and the selected cap."""
    reference = bible.parse(target)
    clues = bible.clue_verses(reference, limit, step)
    assert all(clue.chapter == reference.chapter and clue.book == reference.book for clue in clues)
    assert [clue.verse for clue in clues] == list(range(first, last + 1))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("John", "John"),
        ("John 3", "John 3"),
        ("jn 3 16", "John 3:16"),
        ("Jude", "Jude"),
        ("Jude 5", "Jude 1:5"),
        ("II Timothy 1:7", "2 Timothy 1:7"),
    ],
)
def test_parsing_without_inventing_numbers(bible, raw, expected):
    """Verify reference normalization preserves partial guesses and resolves shorthand."""
    assert str(bible.parse(raw)) == expected


@pytest.mark.parametrize("guess", ["?", "John 900", "John 3:900", "J", "Genesis 0:1"])
def test_rejects_malformed_or_unknown_references(bible, guess):
    """Verify malformed, ambiguous, and out-of-range references raise validation errors."""
    with pytest.raises(ValueError, match=r"Enter|outside"):
        bible.parse(guess)


@pytest.mark.parametrize(
    ("answer", "guess", "total"),
    [
        ("John 3:1", "John 3", 600),
        ("John 3:1", "John", 300),
        ("John 3:1", "John 3:1", 1000),
        ("John 3:1", "", 0),
        ("John 3:36", "John 4:1", 450),
        ("John 21:25", "Acts 1:1", 100),
        ("2 Timothy 1:7", "1 Timothy", 50),
        ("Matthew 13:3", "Mark 4:3", 150),
        ("Psalm 119:100", "Psalm 119:115", 688),
        ("Jude 1:5", "Jude 1:20", 600),
        ("John 3:16", "Genesis 1:1", 0),
    ],
)
def test_round_points(bible, answer, guess, total):
    """Verify scores for exact, partial, related, distant, and blank guesses."""
    assert bible.score(bible.parse(answer), bible.parse(guess), "all").total == total


def test_identical_clues_are_accepted_only_inside_scope(bible):
    """Verify that alternate references with identical text must be in the round scope."""
    copies = next(
        refs
        for refs in bible.by_text.values()
        if len(refs) > 1
        and refs[0].book in bible.sections["gospels"]
        and refs[-1].book not in bible.sections["gospels"]
    )
    assert bible.score(copies[0], copies[-1], "all").total == 1000
    assert bible.score(copies[0], copies[-1], "gospels").total == 0

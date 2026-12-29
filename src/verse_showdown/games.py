from dataclasses import asdict
from random import SystemRandom
from time import time
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlmodel import select

from .engine import HINT_PENALTY, MAX_CLUE_VERSES, MAX_HINT_STEPS, RULESET, Corpus
from .esv import ESVPassage, esv_reference, fetch_esv, reserve_esv_request
from .models import SoloGame
from .security import Db, Player, rate_limit

router = APIRouter(prefix="/solo", tags=["solo practice"])


class NewGame(BaseModel):
    section: str = Field(default="all", max_length=32)
    verse_limit: int = Field(default=MAX_CLUE_VERSES, ge=1, le=MAX_CLUE_VERSES)


class Guess(BaseModel):
    reference: str = Field(max_length=80)


class Clue(BaseModel):
    number: int
    text: str


class RoundResult(BaseModel):
    number: int
    answer: str
    guess: str | None
    total: int
    book: int
    chapter: int
    verse: int
    related: int
    reason: str | None
    hint_penalty: int = 0


class RevealedRound(RoundResult):
    esv_url: str | None = None
    esv_available: bool = False


class GameSummary(BaseModel):
    id: str
    section: str
    ruleset: str
    rounds: int
    completed: int
    total: int


class GamePage(BaseModel):
    games: list[GameSummary]
    next_offset: int | None


class GameView(GameSummary):
    clue: Clue | None
    last_result: RevealedRound | None
    verse_limit: int
    hint_step: int
    hint_penalty: int
    can_expand: bool


def game_summary(game: SoloGame) -> GameSummary:
    """Summarize an owned game without exposing clues or targets."""
    return GameSummary(
        id=game.id,
        section=game.section,
        ruleset=game.ruleset,
        rounds=len(game.targets),
        completed=len(game.results),
        total=sum(result["total"] for result in game.results),
    )


def game_view(game: SoloGame, request: Request) -> GameView:
    """Build the visible game state from committed targets and results.

    Args:
        game: Stored solo game.
        request: Request with access to the corpus and ESV availability.

    Returns:
        The current clue and hint state, plus the most recent revealed result.
    """
    corpus = request.app.state.corpus
    completed = len(game.results)
    clue = None
    can_expand = False
    if completed < len(game.targets):
        target = corpus.parse(game.targets[completed])
        verses = corpus.clue_verses(target, game.verse_limit, game.hint_step)
        clue = Clue(number=completed + 1, text="\n".join(corpus.text[verse] for verse in verses))
        can_expand = game.hint_step < MAX_HINT_STEPS and len(verses) < len(
            corpus.clue_verses(target, game.verse_limit, game.hint_step + 1)
        )
    last_result = None
    if completed:
        result = game.results[-1]
        esv = esv_reference(corpus, result["answer"])
        last_result = RevealedRound(
            **result,
            esv_url=esv.url if esv is not None else None,
            esv_available=esv is not None and request.app.state.esv_http is not None,
        )
    return GameView(
        **game_summary(game).model_dump(),
        clue=clue,
        last_result=last_result,
        verse_limit=game.verse_limit,
        hint_step=game.hint_step,
        hint_penalty=game.hint_step * HINT_PENALTY,
        can_expand=can_expand,
    )


@router.get("/sections")
def list_sections(request: Request) -> dict[str, str]:
    """List the Bible sections available for a solo game.

    Args:
        request: Request with access to the configured corpus.

    Returns:
        A mapping from section identifiers to display labels.
    """
    return request.app.state.corpus.section_labels


@router.get("/games")
def list_games(
    db: Db,
    player: Player,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> GamePage:
    """List the signed-in player's games for resuming them across devices."""
    games = db.exec(
        select(SoloGame)
        .where(SoloGame.account_id == player.id)
        .order_by(SoloGame.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return GamePage(
        games=[game_summary(game) for game in games[:limit]],
        next_offset=offset + limit if len(games) > limit else None,
    )


@router.post("/games", status_code=201)
def start_game(body: NewGame, request: Request, db: Db, player: Player) -> GameView:
    """Start a five-round solo game with a verse limit.

    Args:
        body: Section and maximum clue length selected by the player.
        request: Request with access to the corpus.
        db: Request-scoped database session.
        player: Authenticated owner of the new game.

    Returns:
        The new game and its first clue.

    Raises:
        HTTPException: If the selected section is invalid.
    """
    corpus = request.app.state.corpus
    try:
        targets = corpus.draw(body.section, 5, SystemRandom())
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    game = SoloGame(
        id=uuid4().hex,
        account_id=player.id,
        section=body.section,
        targets=targets,
        ruleset=RULESET,
        verse_limit=body.verse_limit,
        started_at=int(time()),
    )
    db.add(game)
    db.commit()
    db.refresh(game)
    return game_view(game, request)


def player_game(db: Db, player: Player, game_id: str, *, for_update: bool = False) -> SoloGame:
    """Load a game owned by the authenticated player.

    Args:
        db: Request-scoped database session.
        player: Account that must own the game.
        game_id: Game identifier supplied by the caller.
        for_update: Whether to lock the game row for mutation.

    Returns:
        The matching solo game.

    Raises:
        HTTPException: If the game is unavailable to the caller or has an unsupported
            ruleset and is still in progress.
    """
    if len(game_id) != 32:
        raise HTTPException(404, "Game not found.")
    statement = select(SoloGame).where(SoloGame.id == game_id, SoloGame.account_id == player.id)
    if for_update:
        statement = statement.with_for_update()
    game = db.exec(statement).one_or_none()
    if game is None:
        raise HTTPException(404, "Game not found.")
    if game.ruleset not in {RULESET, "asv-playtest-1"} and len(game.results) < len(game.targets):
        raise HTTPException(409, "This game uses a previous ruleset.")
    return game


@router.get("/games/{game_id}")
def get_game(game_id: str, request: Request, db: Db, player: Player) -> GameView:
    """Return the current state of a solo game.

    Args:
        game_id: Identifier of the game to resume or review.
        request: Request with access to the corpus and ESV settings.
        db: Request-scoped database session.
        player: Authenticated owner of the game.

    Returns:
        The current clue and latest revealed result.

    Raises:
        HTTPException: If the player cannot access or resume the game.
    """
    return game_view(player_game(db, player, game_id), request)


@router.get("/games/{game_id}/rounds/{number}/esv")
def get_esv_passage(
    game_id: str, number: int, request: Request, db: Db, player: Player
) -> ESVPassage:
    """Fetch the ESV text for a revealed answer.

    Args:
        game_id: Identifier of the player's solo game.
        number: One-based number of the revealed round.
        request: Request with access to the ESV provider client and quotas.
        db: Request-scoped database session.
        player: Authenticated owner of the game.

    Returns:
        The requested ESV verse with attribution and an ESV.org link.

    Raises:
        HTTPException: If the round is unavailable, the lookup is limited, or the
            provider cannot return the exact verse.
    """
    game = player_game(db, player, game_id)
    if not 0 < number <= len(game.results):
        raise HTTPException(404, "Round has not been revealed.")
    reference = esv_reference(request.app.state.corpus, game.results[number - 1]["answer"])
    if reference is None:
        raise HTTPException(404, "No ESV reference is available for this answer.")
    client = request.app.state.esv_http
    key = request.app.state.settings.esv_api_key
    if client is None or key is None:
        raise HTTPException(503, "Inline ESV text is unavailable. Open the reference on ESV.org.")
    rate_limit(request, "esv-player", player.id, 10, 60)
    reserve_esv_request(request)
    return fetch_esv(client, reference, key.get_secret_value())


@router.post("/guess-preview")
def preview(body: Guess, request: Request, player: Player) -> dict[str, str | None]:
    """Preview how a guess will be interpreted.

    Args:
        body: Guess text to validate.
        request: Request with access to the corpus.
        player: Authenticated caller required for guess previews.

    Returns:
        The normalized reference, or null for a pass.

    Raises:
        HTTPException: If the text cannot be resolved to a reference.
    """
    guess = parse_guess(request.app.state.corpus, body.reference)
    return {"reference": str(guess) if guess is not None else None}


def parse_guess(corpus: Corpus, value: str):
    """Translate parser errors into API validation errors.

    Args:
        corpus: Corpus used to validate the reference.
        value: Guess text submitted by the player.

    Returns:
        The parsed reference, or None for a pass.

    Raises:
        HTTPException: If the reference parser rejects the text.
    """
    try:
        return corpus.parse(value)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.put("/games/{game_id}/rounds/{number}/guess")
def submit_guess(
    game_id: str, number: int, body: Guess, request: Request, db: Db, player: Player
) -> GameView:
    """Score a guess, reveal the answer, and advance the game.

    A retry of the same normalized guess returns the saved game state.

    Args:
        game_id: Identifier of the player's solo game.
        number: One-based round number being answered.
        body: Guess text, with an empty value representing a pass.
        request: Request with access to the corpus.
        db: Request-scoped database session used to lock and update the game.
        player: Authenticated owner of the game.

    Returns:
        The game state with the score after any hint penalty and the next clue.

    Raises:
        HTTPException: If the game or round is unavailable or the guess is invalid.
    """
    game = player_game(db, player, game_id, for_update=True)
    corpus = request.app.state.corpus
    guess = parse_guess(corpus, body.reference)
    shown_guess = str(guess) if guess is not None else None
    if 0 < number <= len(game.results) and game.results[number - 1]["guess"] == shown_guess:
        return game_view(game, request)
    if number != len(game.results) + 1 or number > len(game.targets):
        raise HTTPException(409, "That round is closed or has not opened.")
    target = corpus.parse(game.targets[number - 1])
    points = corpus.score(target, guess, game.section)
    penalty = game.hint_step * HINT_PENALTY
    result = RoundResult(
        number=number,
        answer=str(target),
        guess=shown_guess,
        total=max(0, points.total - penalty),
        hint_penalty=penalty,
        **asdict(points),
    )
    game.results = [*game.results, result.model_dump()]
    game.hint_step = 0
    if len(game.results) == len(game.targets):
        game.completed_at = int(time())
    db.commit()
    db.refresh(game)
    return game_view(game, request)


@router.put("/games/{game_id}/rounds/{number}/hints/{step}")
def expand_clue(
    game_id: str, number: int, step: int, request: Request, db: Db, player: Player
) -> GameView:
    """Expand the active clue by one hint step.

    A retry of an applied step returns the current state without charging it again.

    Args:
        game_id: Identifier of the player's solo game.
        number: One-based number of the active round.
        step: Requested hint step, either 1 or 2.
        request: Request with access to the corpus.
        db: Request-scoped database session used to lock and update the game.
        player: Authenticated owner of the game.

    Returns:
        The game state with the expanded clue and updated hint penalty.

    Raises:
        HTTPException: If the round is closed, the game is inaccessible, or the step
            would exceed the available context.
    """
    game = player_game(db, player, game_id, for_update=True)
    if number != len(game.results) + 1 or number > len(game.targets):
        raise HTTPException(409, "That round is closed or has not opened.")
    view = game_view(game, request)
    if step == game.hint_step and step > 0:
        return view
    if step != game.hint_step + 1 or not view.can_expand:
        raise HTTPException(409, "That hint is unavailable.")
    game.hint_step = step
    db.commit()
    db.refresh(game)
    return game_view(game, request)

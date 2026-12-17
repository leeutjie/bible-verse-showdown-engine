from dataclasses import asdict
from random import SystemRandom
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import select

from .engine import RULESET, Corpus
from .esv import ESVPassage, esv_reference, fetch_esv, reserve_esv_request
from .models import SoloGame
from .security import Db, Player, rate_limit

router = APIRouter(prefix="/solo", tags=["solo practice"])


class NewGame(BaseModel):
    section: str = Field(default="all", max_length=32)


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


class RevealedRound(RoundResult):
    esv_url: str | None = None
    esv_available: bool = False


class GameView(BaseModel):
    id: str
    section: str
    ruleset: str
    rounds: int
    completed: int
    total: int
    clue: Clue | None
    last_result: RevealedRound | None


def game_view(game: SoloGame, request: Request) -> GameView:
    corpus = request.app.state.corpus
    completed = len(game.results)
    clue = None
    if completed < len(game.targets):
        target = corpus.parse(game.targets[completed])
        clue = Clue(number=completed + 1, text=corpus.text[target])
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
        id=game.id,
        section=game.section,
        ruleset=game.ruleset,
        rounds=len(game.targets),
        completed=completed,
        total=sum(result["total"] for result in game.results),
        clue=clue,
        last_result=last_result,
    )


@router.get("/sections")
def list_sections(request: Request) -> dict[str, str]:
    return request.app.state.corpus.section_labels


@router.post("/games", status_code=201)
def start_game(body: NewGame, request: Request, db: Db, player: Player) -> GameView:
    corpus = request.app.state.corpus
    try:
        targets = corpus.draw(body.section, 5, SystemRandom())
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    game = SoloGame(
        id=uuid4().hex, account_id=player.id, section=body.section, targets=targets, ruleset=RULESET
    )
    db.add(game)
    db.commit()
    db.refresh(game)
    return game_view(game, request)


def player_game(db: Db, player: Player, game_id: str, *, for_update: bool = False) -> SoloGame:
    if len(game_id) != 32:
        raise HTTPException(404, "Game not found.")
    statement = select(SoloGame).where(SoloGame.id == game_id, SoloGame.account_id == player.id)
    if for_update:
        statement = statement.with_for_update()
    game = db.exec(statement).one_or_none()
    if game is None:
        raise HTTPException(404, "Game not found.")
    if game.ruleset != RULESET and len(game.results) < len(game.targets):
        raise HTTPException(409, "This game uses a previous ruleset.")
    return game


@router.get("/games/{game_id}")
def get_game(game_id: str, request: Request, db: Db, player: Player) -> GameView:
    return game_view(player_game(db, player, game_id), request)


@router.get("/games/{game_id}/rounds/{number}/esv")
def get_esv_passage(
    game_id: str, number: int, request: Request, db: Db, player: Player
) -> ESVPassage:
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
    guess = parse_guess(request.app.state.corpus, body.reference)
    return {"reference": str(guess) if guess is not None else None}


def parse_guess(corpus: Corpus, value: str):
    try:
        return corpus.parse(value)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.put("/games/{game_id}/rounds/{number}/guess")
def submit_guess(
    game_id: str, number: int, body: Guess, request: Request, db: Db, player: Player
) -> GameView:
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
    result = RoundResult(
        number=number, answer=str(target), guess=shown_guess, total=points.total, **asdict(points)
    )
    game.results = [*game.results, result.model_dump()]
    db.commit()
    db.refresh(game)
    return game_view(game, request)

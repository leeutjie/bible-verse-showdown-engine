"""Manage authenticated, separate-device quote rounds."""

from secrets import choice
from time import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from .games import Guess, parse_guess
from .models import Account, QuotePlayer, QuoteRoom
from .quote_search import MAX_QUOTE_LENGTH, quote_search
from .security import Db, Player, rate_limit

router = APIRouter(prefix="/quote/rooms", tags=["quote rooms"])
RULESET = "asv-quote-1"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
ROOM_LIMIT = 50
Phase = Literal["lobby", "open", "locked", "revealed"]
Role = Literal["host", "player"]


class Quote(BaseModel):
    quote: str = Field(max_length=MAX_QUOTE_LENGTH)


class RoomSummary(BaseModel):
    code: str
    phase: Phase
    role: Role
    quote: str | None


class PlayerView(BaseModel):
    id: str
    display_name: str
    role: Role
    eligible: bool


class CandidateView(BaseModel):
    reference: str
    text: str
    score: int


class ResultView(BaseModel):
    id: str
    display_name: str
    guess: str | None
    total: int
    reason: str | None
    distance: int | None


class RoomView(RoomSummary):
    ruleset: str
    players: list[PlayerView]
    submitted_count: int
    eligible: bool
    my_guess: str | None
    my_submitted: bool
    candidates: list[CandidateView]
    results: list[ResultView]


def room_summary(room: QuoteRoom, account_id: str) -> RoomSummary:
    return RoomSummary(
        code=room.code,
        phase=room.phase,
        role="host" if room.host_id == account_id else "player",
        quote=room.quote,
    )


def room_view(db: Session, room: QuoteRoom, player: Account) -> RoomView:
    rows = list(
        db.exec(
            select(QuotePlayer, Account.display_name)
            .join(Account, Account.id == QuotePlayer.account_id)
            .where(QuotePlayer.room_code == room.code)
        )
    )
    rows.sort(
        key=lambda row: (row[0].account_id != room.host_id, row[1].casefold(), row[0].account_id)
    )
    own = next((member for member, _ in rows if member.account_id == player.id), None)
    if own is None:
        raise HTTPException(404, "Room not found.")

    candidates, results = [], []
    if room.phase == "revealed":
        candidates = [CandidateView.model_validate(candidate) for candidate in room.candidates]
        results = [
            ResultView(
                id=member.account_id,
                display_name=name,
                guess=member.guess,
                total=member.total,
                reason=member.reason,
                distance=member.distance,
            )
            for member, name in rows
            if member.total is not None
        ]
        results.sort(key=lambda result: -result.total)

    return RoomView(
        **room_summary(room, player.id).model_dump(),
        ruleset=room.ruleset,
        players=[
            PlayerView(
                id=member.account_id,
                display_name=name,
                role="host" if member.account_id == room.host_id else "player",
                eligible=member.eligible,
            )
            for member, name in rows
        ],
        submitted_count=sum(member.eligible and member.submitted for member, _ in rows),
        eligible=own.eligible,
        my_guess=own.guess,
        my_submitted=own.submitted,
        candidates=candidates,
        results=results,
    )


def commit_room_view(db: Session, room: QuoteRoom, player: Account) -> RoomView:
    """Build a consistent response while the write still owns the room lock."""
    view = room_view(db, room, player)
    db.commit()
    return view


def load_room(
    db: Session,
    code: str,
    player: Account,
    *,
    joining: bool = False,
    for_update: bool = False,
    host_only: bool = False,
) -> QuoteRoom:
    code = code.upper()
    if len(code) != CODE_LENGTH or any(char not in CODE_ALPHABET for char in code):
        raise HTTPException(404, "Room not found.")
    statement = select(QuoteRoom).where(QuoteRoom.code == code)
    if for_update:
        statement = statement.with_for_update()
    room = db.exec(statement).one_or_none()
    if room is None or (not joining and db.get(QuotePlayer, (code, player.id)) is None):
        raise HTTPException(404, "Room not found.")
    if host_only and room.host_id != player.id:
        raise HTTPException(403, "Only the host can do that.")
    return room


def room_players(db: Session, room: QuoteRoom) -> list[QuotePlayer]:
    return list(db.exec(select(QuotePlayer).where(QuotePlayer.room_code == room.code)))


@router.get("")
def list_rooms(db: Db, player: Player) -> list[RoomSummary]:
    """List the account's latest rooms across browsers and devices."""
    rooms = db.exec(
        select(QuoteRoom)
        .join(QuotePlayer, QuotePlayer.room_code == QuoteRoom.code)
        .where(QuotePlayer.account_id == player.id)
        .order_by(QuoteRoom.created_at.desc(), QuoteRoom.code)
        .limit(100)
    )
    return [room_summary(room, player.id) for room in rooms]


@router.post("", status_code=201)
def create_room(request: Request, db: Db, player: Player) -> RoomView:
    """Start a room and issue a shareable join code."""
    rate_limit(request, "quote-room-create", player.id, 10, 60)
    code = "".join(choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    room = QuoteRoom(
        code=code, host_id=player.id, created_at=int(time()), phase="lobby", ruleset=RULESET
    )
    db.add(room)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if db.get(QuoteRoom, code) is None:
            raise
        raise HTTPException(503, "Could not create a room. Try again.") from None
    db.add(QuotePlayer(room_code=code, account_id=player.id))
    return commit_room_view(db, room, player)


@router.get("/{code}")
def get_room(code: str, request: Request, db: Db, player: Player) -> RoomView:
    """Return the current public state and this player's private guess."""
    rate_limit(request, "quote-state", player.id, 30, 60)
    return room_view(db, load_room(db, code, player), player)


@router.post("/{code}/join")
def join_room(code: str, db: Db, player: Player) -> RoomView:
    """Join a lobby or watch a round whose roster has already been frozen."""
    room = load_room(db, code, player, for_update=True, joining=True)
    if db.get(QuotePlayer, (room.code, player.id)) is None:
        if len(room_players(db, room)) >= ROOM_LIMIT:
            raise HTTPException(409, "This room is full.")
        db.add(QuotePlayer(room_code=room.code, account_id=player.id))
        return commit_room_view(db, room, player)
    return room_view(db, room, player)


@router.put("/{code}/open")
def open_round(code: str, body: Quote, request: Request, db: Db, player: Player) -> RoomView:
    """Commit a target and freeze the roster before opening guesses."""
    quote = " ".join(body.quote.split())
    if not quote.isprintable():
        raise HTTPException(422, "Enter a quote with printable text.")
    room = load_room(db, code, player, for_update=True, host_only=True)
    if room.phase != "lobby":
        if room.quote == quote:
            return room_view(db, room, player)
        raise HTTPException(409, "The quote has already been committed.")
    rate_limit(request, "quote-match", player.id, 8, 60)
    try:
        candidates = quote_search(request.app.state.corpus).match(quote)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if not candidates:
        raise HTTPException(422, "No close ASV match. Try a longer or more exact quote.")
    for member in room_players(db, room):
        member.eligible = True
    room.quote = quote
    room.candidates = candidates
    room.phase = "open"
    return commit_room_view(db, room, player)


@router.put("/{code}/guess")
def submit_guess(code: str, body: Guess, request: Request, db: Db, player: Player) -> RoomView:
    """Save the player's latest valid guess while the round is open."""
    room = load_room(db, code, player, for_update=True)
    if room.phase != "open":
        raise HTTPException(409, "Guesses are closed.")
    member = db.get(QuotePlayer, (room.code, player.id))
    if not member.eligible:
        raise HTTPException(409, "This round was already open when you joined.")
    guess = parse_guess(request.app.state.corpus, body.reference)
    member.guess = str(guess) if guess else None
    member.submitted = True
    return commit_room_view(db, room, player)


@router.put("/{code}/lock")
def lock_round(code: str, request: Request, db: Db, player: Player) -> RoomView:
    """Freeze and score the latest guesses while keeping results private."""
    room = load_room(db, code, player, for_update=True, host_only=True)
    if room.phase in {"locked", "revealed"}:
        return room_view(db, room, player)
    if room.phase != "open":
        raise HTTPException(409, "Open guesses first.")
    corpus = request.app.state.corpus
    target = corpus.parse(room.candidates[0]["anchor"])
    for member in room_players(db, room):
        if not member.eligible:
            continue
        guess = corpus.parse(member.guess) if member.guess is not None else None
        points = corpus.score(target, guess, "all", allow_identical_text=False)
        member.total = points.total
        member.reason = points.reason
        if guess is not None and guess.verse is not None:
            member.distance = abs(corpus.order[guess] - corpus.order[target])
    room.phase = "locked"
    return commit_room_view(db, room, player)


@router.put("/{code}/reveal")
def reveal_round(code: str, db: Db, player: Player) -> RoomView:
    """Publish candidates and results to the room after locking guesses."""
    room = load_room(db, code, player, for_update=True, host_only=True)
    if room.phase == "locked":
        room.phase = "revealed"
        return commit_room_view(db, room, player)
    if room.phase != "revealed":
        raise HTTPException(409, "Lock guesses first.")
    return room_view(db, room, player)


def delete_account_quote_data(db: Session, account_id: str) -> None:
    """Delete owned rooms and remove the account's private and revealed entries."""
    memberships = select(QuotePlayer.room_code).where(QuotePlayer.account_id == account_id)
    affected_rooms = db.exec(
        select(QuoteRoom.code)
        .where(or_(QuoteRoom.host_id == account_id, QuoteRoom.code.in_(memberships)))
        .order_by(QuoteRoom.code)
        .with_for_update()
    ).all()
    if affected_rooms:
        owned_rooms = select(QuoteRoom.code).where(QuoteRoom.host_id == account_id)
        db.exec(
            delete(QuotePlayer).where(
                or_(QuotePlayer.account_id == account_id, QuotePlayer.room_code.in_(owned_rooms))
            )
        )
        db.exec(delete(QuoteRoom).where(QuoteRoom.host_id == account_id))

from pathlib import Path

import pytest
from sqlmodel import Session
from test_api import client as shared_client
from test_api import signup

from verse_showdown.engine import Corpus
from verse_showdown.models import QuotePlayer, QuoteRoom
from verse_showdown.quote_search import QuoteSearch

ROOMS = "/api/quote/rooms"
ASV = Path(__file__).resolve().parents[1] / "src/verse_showdown/data/asv.txt"
client = shared_client


def test_quote_match_ranking_and_references():
    search = QuoteSearch(Corpus(ASV))
    exact = search.match("God, so LOVED the world!")
    assert exact[0]["reference"] == "John 3:16"
    assert exact[0]["score"] == 100
    assert len(exact) <= 50
    fuzzy = search.match("for God so lovd teh world")
    assert fuzzy[0]["reference"] == "John 3:16"
    assert 72 <= fuzzy[0]["score"] < 100
    cross_verse = search.match("the heavens and the earth and the earth was waste and void")
    assert cross_verse[0]["reference"] == "Genesis 1:1\u20132"
    assert cross_verse[0]["anchor"] == "Genesis 1:1"
    assert cross_verse[0]["score"] == 100
    repeated = search.match("God created")
    assert [candidate["reference"] for candidate in repeated[:2]] == [
        "Genesis 1:1",
        "Genesis 1:21",
    ]
    assert search.match("zippity flurble wabash zzzzzzz") == []
    with pytest.raises(ValueError, match="Add more words"):
        search.match("and the")


def switch_player(browser, token):
    browser.cookies.clear()
    browser.cookies.set("vs_session", token)


def new_player(browser):
    browser.cookies.clear()
    name = signup(browser)
    return name, browser.cookies.get("vs_session")


def test_quote_room_commit_lock_reveal_and_resume(client):
    assert client.get(ROOMS).status_code == 401
    host, host_token = new_player(client)
    created = client.post(ROOMS, json={})
    assert created.status_code == 201, created.text
    code = created.json()["code"]
    room = f"{ROOMS}/{code}"
    assert created.json()["phase"] == "lobby"

    player, player_token = new_player(client)
    assert client.get(room).status_code == 404
    assert client.post(f"{ROOMS}/{code.lower()}/join", json={}).json()["role"] == "player"
    assert client.put(f"{room}/guess", json={"reference": "John 3:15"}).status_code == 409
    assert client.put(f"{room}/open", json={"quote": "God so loved the world"}).status_code == 403
    assert client.put(f"{room}/lock", json={}).status_code == 403

    switch_player(client, host_token)
    assert client.put(f"{room}/reveal", json={}).status_code == 409
    assert (
        client.put(f"{room}/open", json={"quote": "zippity flurble wabash zzzzzz"}).status_code
        == 422
    )
    opening = client.put(f"{room}/open", json={"quote": "God so loved the world"}).json()
    assert opening["phase"] == "open"
    assert opening["eligible"]
    assert opening["candidates"] == opening["results"] == []
    assert len(opening["players"]) == 2
    assert client.put(f"{room}/open", json={"quote": "In the beginning"}).status_code == 409
    assert client.put(f"{room}/reveal", json={}).status_code == 409

    _, late_token = new_player(client)
    observer = client.post(f"{room}/join", json={}).json()
    assert not observer["eligible"]
    assert client.put(f"{room}/guess", json={"reference": "John 3:16"}).status_code == 409

    switch_player(client, player_token)
    first_guess = client.put(f"{room}/guess", json={"reference": "John 3:16"}).json()
    assert first_guess["my_submitted"]
    assert first_guess["my_guess"] == "John 3:16"
    change = client.put(f"{room}/guess", json={"reference": "Jn 3:15"}).json()
    assert change["my_guess"] == "John 3:15"
    assert client.get(ROOMS).json()[0]["code"] == code
    assert client.get(room).json()["my_guess"] == "John 3:15"

    switch_player(client, host_token)
    locked = client.put(f"{room}/lock", json={}).json()
    assert locked["phase"] == "locked"
    assert locked["submitted_count"] == 1
    assert locked["my_guess"] is None
    assert locked["candidates"] == locked["results"] == []
    assert "John 3:15" not in str(locked)

    switch_player(client, player_token)
    assert client.put(f"{room}/guess", json={"reference": "John 3:16"}).status_code == 409
    switch_player(client, host_token)
    revealed = client.put(f"{room}/reveal", json={}).json()
    assert revealed["phase"] == "revealed"
    assert revealed["candidates"][0]["reference"] == "John 3:16"
    assert revealed["candidates"][0]["score"] == 100
    assert "anchor" not in revealed["candidates"][0]
    first, second = revealed["results"]
    assert (first["display_name"], first["guess"], first["total"], first["distance"]) == (
        player,
        "John 3:15",
        800,
        1,
    )
    assert (second["display_name"], second["guess"], second["total"], second["reason"]) == (
        host,
        None,
        0,
        "Pass",
    )
    assert client.put(f"{room}/reveal", json={}).json() == revealed

    switch_player(client, late_token)
    assert client.get(room).json()["results"] == revealed["results"]


def test_removing_a_profile_erases_quote_data(client):
    _, host_token = new_player(client)
    code = client.post(ROOMS, json={}).json()["code"]
    room = f"{ROOMS}/{code}"
    guest, guest_token = new_player(client)
    guest_id = next(
        player["id"]
        for player in client.post(f"{room}/join", json={}).json()["players"]
        if player["display_name"] == guest
    )
    switch_player(client, host_token)
    assert client.put(f"{room}/open", json={"quote": "God so loved the world"}).status_code == 200
    switch_player(client, guest_token)
    assert client.put(f"{room}/guess", json={"reference": "John 3:16"}).status_code == 200
    switch_player(client, host_token)
    assert client.put(f"{room}/lock", json={}).status_code == 200
    assert any(
        row["id"] == guest_id for row in client.put(f"{room}/reveal", json={}).json()["results"]
    )

    switch_player(client, guest_token)
    assert (
        client.request("DELETE", "/api/profile", json={"confirmation": "DELETE"}).status_code == 204
    )
    switch_player(client, host_token)
    assert all(row["id"] != guest_id for row in client.get(room).json()["results"])
    assert (
        client.request("DELETE", "/api/profile", json={"confirmation": "DELETE"}).status_code == 204
    )
    with Session(client.app.state.database) as db:
        assert db.get(QuoteRoom, code) is None
        assert db.get(QuotePlayer, (code, guest_id)) is None

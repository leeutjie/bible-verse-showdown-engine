from dataclasses import dataclass
from secrets import token_urlsafe
from urllib.parse import quote_plus

from fastapi import HTTPException, Request
from httpx import Client, HTTPError
from pydantic import BaseModel, ValidationError
from redis.exceptions import RedisError

from .engine import Corpus

ESV_TEXT_URL = "https://api.esv.org/v3/passage/text/"
ESV_QUOTA_KEY = "verse-showdown:esv:quota"
# Reserve an upstream request atomically across all workers and all three rolling windows.
ESV_QUOTA = """
local timestamp = redis.call('TIME')
local now = tonumber(timestamp[1]) * 1000 + math.floor(tonumber(timestamp[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - 86400000)
local retry = 0
for _, window in ipairs({{60000, 60}, {3600000, 1000}, {86400000, 5000}}) do
    local cutoff = '(' .. (now - window[1])
    if redis.call('ZCOUNT', KEYS[1], cutoff, '+inf') >= window[2] then
        local oldest = redis.call('ZRANGEBYSCORE', KEYS[1], cutoff, '+inf',
                                  'WITHSCORES', 'LIMIT', 0, 1)
        retry = math.max(retry, math.ceil((tonumber(oldest[2]) + window[1] - now) / 1000))
    end
end
if retry > 0 then return retry end
redis.call('ZADD', KEYS[1], now, ARGV[1])
redis.call('PEXPIRE', KEYS[1], 86400000)
return 0
"""


@dataclass(frozen=True)
class ESVReference:
    passage_id: int
    url: str


class ESVPassage(BaseModel):
    text: str
    url: str


class ProviderPassages(BaseModel):
    parsed: list[tuple[int, int]]
    passages: list[str]


def esv_reference(corpus: Corpus, value: str) -> ESVReference | None:
    """Map a complete ASV reference to an ESV request and reading link.

    Args:
        corpus: Corpus used to validate the reference and resolve book order.
        value: Formatted scripture reference.

    Returns:
        The numeric ESV passage identifier and reading link, or None for an invalid
        or incomplete reference.
    """
    try:
        reference = corpus.parse(value)
    except ValueError:
        return None
    if reference is None or reference.chapter is None or reference.verse is None:
        return None
    # The bundled 66 books use the same numbered book order as the ESV API.
    book = tuple(corpus.by_book).index(reference.book) + 1
    passage_id = book * 1_000_000 + reference.chapter * 1_000 + reference.verse
    encoded = quote_plus(str(reference), safe=":")
    return ESVReference(passage_id, f"https://www.esv.org/{encoded}/")


def reserve_esv_request(request: Request) -> None:
    """Reserve one lookup within the shared ESV request budget.

    Args:
        request: Request with access to the Redis quota counter.

    Raises:
        HTTPException: If Redis is unavailable or a quota window is full.
    """
    try:
        retry = request.app.state.redis.eval(ESV_QUOTA, 1, ESV_QUOTA_KEY, token_urlsafe(16))
    except RedisError:
        raise HTTPException(
            503, "ESV text is temporarily unavailable. Open it on ESV.org."
        ) from None
    if retry > 0:
        raise HTTPException(
            429,
            "ESV lookups are temporarily limited. Open the reference on ESV.org.",
            headers={"Retry-After": str(retry)},
        )


def fetch_esv(client: Client, reference: ESVReference, key: str) -> ESVPassage:
    """Fetch one ESV verse and verify the returned reference.

    Args:
        client: HTTP client for the Crossway passage endpoint.
        reference: Exact verse identifier and reading link.
        key: Server-side Crossway API credential.

    Returns:
        The passage with publisher attribution and its ESV.org link.

    Raises:
        HTTPException: If the provider is unavailable or the exact verse is missing.
    """
    try:
        response = client.get(
            ESV_TEXT_URL,
            headers={"Authorization": f"Token {key}"},
            params={
                "q": reference.passage_id,
                "include-passage-references": "false",
                "include-verse-numbers": "false",
                "include-first-verse-numbers": "false",
                "include-headings": "false",
                "include-footnotes": "false",
                "include-short-copyright": "false",
                "include-copyright": "true",
            },
        )
        response.raise_for_status()
        payload = ProviderPassages.model_validate_json(response.content)
    except HTTPError, ValidationError:
        raise HTTPException(
            503, "ESV text is temporarily unavailable. Open it on ESV.org."
        ) from None
    if (
        payload.parsed != [(reference.passage_id, reference.passage_id)]
        or len(payload.passages) != 1
        or not payload.passages[0].strip()
    ):
        raise HTTPException(
            404, "An exact ESV passage was not available. Open the reference on ESV.org."
        )
    return ESVPassage(text=payload.passages[0], url=reference.url)

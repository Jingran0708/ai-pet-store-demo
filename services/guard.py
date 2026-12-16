"""
services/guard.py
Protection for the public endpoints: rate limits and input checks.
Counters are in memory, so they reset on restart and are per server process.
"""
import re
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

_hits: dict = defaultdict(deque)
_EMAIL = re.compile(r"[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[A-Za-z]{2,}")
_BUSY = "Too many requests. Please wait a minute and try again."


def _client_ip(request: Request) -> str:
    """Render sits behind Cloudflare, which sets CF-Connecting-IP itself."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return (request.headers.get("cf-connecting-ip") or forwarded
            or (request.client.host if request.client else "unknown"))


def _count(key: tuple, limit: int, seconds: int) -> bool:
    now = time.monotonic()
    hits = _hits[key]
    while hits and now - hits[0] > seconds:
        hits.popleft()
    if len(hits) >= limit:
        return False
    hits.append(now)
    return True


def rate_limit(name: str, per_visitor: int, seconds: int, total_per_hour: int = 0):
    """Route dependency. total_per_hour also caps all visitors together (protects the AI bill)."""
    async def check(request: Request):
        if len(_hits) > 5000:      # forget visitors who have been idle for an hour
            now = time.monotonic()
            for key in [k for k, h in _hits.items() if not h or now - h[-1] > 3600]:
                del _hits[key]
        if not _count((name, _client_ip(request)), per_visitor, seconds):
            raise HTTPException(429, _BUSY)
        if total_per_hour and not _count((name, "*"), total_per_hour, 3600):
            print(f"[guard] hourly total reached for {name}")
            raise HTTPException(429, _BUSY)
    return check


async def json_body(request: Request) -> dict:
    """The request's JSON object, or a 400 error."""
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(400, "Invalid request.")
    return body


def field(body: dict, key: str, limit: int = 200) -> str:
    value = body.get(key)
    return str(value).strip()[:limit] if isinstance(value, (str, int, float)) else ""


def valid_email(address: str) -> bool:
    return len(address) <= 200 and bool(_EMAIL.fullmatch(address))

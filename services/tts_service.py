"""
services/tts_service.py
Text-to-speech via OpenAI. Returns MP3 bytes.
The voice, model and speaking style are set in config.py.
"""
import time
from collections import OrderedDict, deque

import httpx
from config import (
    OPENAI_API_KEY, TTS_MODEL, TTS_VOICE, TTS_INSTRUCTIONS,
    TTS_MAX_PER_SESSION, TTS_MAX_PER_HOUR,
)

# Repeated lines (goodbyes, confirmations) are served from memory, not billed again
_CACHE_SIZE = 50
_cache: "OrderedDict[str, bytes]" = OrderedDict()

# Spending guard: every uncached request costs money, so cap them
_recent: deque = deque()


class TTSLimitReached(RuntimeError):
    pass


def _check_limits(state: dict) -> None:
    now = time.monotonic()
    while _recent and now - _recent[0] > 3600:
        _recent.popleft()
    if len(_recent) >= TTS_MAX_PER_HOUR or state.get("tts_count", 0) >= TTS_MAX_PER_SESSION:
        raise TTSLimitReached("Voice limit reached.")
    _recent.append(now)
    state["tts_count"] = state.get("tts_count", 0) + 1


async def synthesize(text: str, state: dict) -> bytes:
    """
    Turn text into speech for the given chat session.
    Raises TTSLimitReached when a cap is hit, RuntimeError on API or network failure.
    """
    if text in _cache:
        _cache.move_to_end(text)
        return _cache[text]

    _check_limits(state)
    api_key = OPENAI_API_KEY.encode("ascii", errors="ignore").decode("ascii")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                "https://api.openai.com/v1/audio/speech",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": TTS_MODEL,
                    "voice": TTS_VOICE,
                    "input": text,
                    "instructions": TTS_INSTRUCTIONS,
                    "response_format": "mp3",
                },
            )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"network error: {type(exc).__name__}") from exc
    if response.status_code != 200:
        raise RuntimeError(f"OpenAI returned {response.status_code}: {response.text[:200]}")

    _cache[text] = response.content
    if len(_cache) > _CACHE_SIZE:
        _cache.popitem(last=False)
    return response.content

"""
routers/tts.py
POST /tts — speak a chat reply. Body: {"text", "session_id"}. Returns audio/mpeg.

Needs a live chat session, so the endpoint can't be used as a free TTS service.
On any error the frontend falls back to the browser's built-in voice.
"""
from fastapi import APIRouter, HTTPException, Request, Response
from config import TTS_MAX_CHARS
from services import tts_service
from services.guard import json_body
from services.session_service import get_session

router = APIRouter()


@router.post("/tts")
async def tts(request: Request):
    body = await json_body(request)
    text = str(body.get("text") or "").strip()
    state = get_session(str(body.get("session_id") or ""))

    if not state:
        raise HTTPException(status_code=403, detail="No active chat session.")
    if not text or len(text) > TTS_MAX_CHARS:
        raise HTTPException(status_code=400, detail=f"Text must be 1-{TTS_MAX_CHARS} characters.")

    try:
        audio = await tts_service.synthesize(text, state)
    except tts_service.TTSLimitReached as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except RuntimeError as exc:
        print(f"[tts] {exc}")
        raise HTTPException(status_code=502, detail="Voice service unavailable.")
    return Response(content=audio, media_type="audio/mpeg")

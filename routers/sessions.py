"""
routers/sessions.py
POST /session/start        — create a new session, return session_id + initial state
GET  /session/{session_id} — is this session still alive, and at which stage

Customer details are never returned here: anyone can call these routes.
A staff view needs a login first.
"""
from fastapi import APIRouter, Depends, Request, HTTPException
from agents import REGISTRY
from services.guard import json_body, rate_limit
from services.session_service import create_session, get_session

router = APIRouter(prefix="/session")


def _public(state: dict) -> dict:
    return {k: state[k] for k in ("session_id", "flow", "stage")}


@router.post("/start", dependencies=[Depends(rate_limit("session", 30, 300))])
async def start_session(request: Request):
    flow = (await json_body(request)).get("flow")
    return _public(create_session(flow if flow in REGISTRY else "buy-pet"))


@router.get("/{session_id}")
async def get_session_state(session_id: str):
    state = get_session(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found or expired.")
    return _public(state)

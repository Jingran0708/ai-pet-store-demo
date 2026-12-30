"""
services/call_store.py
Keeps phone calls that are still going on.

Memory is used first. Each turn is also saved to the database, so a call can carry
on after the server restarts. Records older than a day are deleted.
A database problem is logged and never interrupts the call.
"""
import json
import time
from typing import Optional

from sqlalchemy import delete, insert, select

from services.db import engine, phone_calls

KEEP_SECONDS = 86400

_calls: dict = {}       # call_sid -> (time last used, call)


def remember(call_sid: str, call: dict) -> None:
    _calls[call_sid] = (time.time(), call)


def recall(call_sid: str) -> Optional[dict]:
    return _calls[call_sid][1] if call_sid in _calls else None


def load(call_sid: str) -> Optional[dict]:
    """Read a call back from the database (blocking)."""
    try:
        with engine.connect() as db:
            data = db.scalar(select(phone_calls.c.data).where(phone_calls.c.call_sid == call_sid))
        return json.loads(data) if data else None
    except Exception as exc:
        print(f"[phone] could not load the call: {type(exc).__name__}")
        return None


def save(call_sid: str, data: str) -> None:
    """Write a call, already turned into JSON, to the database (blocking)."""
    try:
        with engine.begin() as db:
            db.execute(delete(phone_calls).where(phone_calls.c.call_sid == call_sid))
            db.execute(insert(phone_calls).values(call_sid=call_sid, data=data, updated_at=int(time.time())))
    except Exception as exc:
        print(f"[phone] could not save the call: {type(exc).__name__}")


def forget_old() -> None:
    """Delete calls that ended long ago, from memory and the database (blocking)."""
    cutoff = time.time() - KEEP_SECONDS
    for sid in [sid for sid, (used, _) in list(_calls.items()) if used < cutoff]:
        _calls.pop(sid, None)
    try:
        with engine.begin() as db:
            db.execute(delete(phone_calls).where(phone_calls.c.updated_at < int(cutoff)))
    except Exception as exc:
        print(f"[phone] could not delete old calls: {type(exc).__name__}")

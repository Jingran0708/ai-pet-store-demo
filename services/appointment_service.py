"""
services/appointment_service.py
All appointment slot logic in one place. Bookings are kept in the database (services/db.py).
"""
import secrets
from datetime import datetime, timedelta
from typing import List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from config import APPOINTMENT_ADVANCE_HOURS, SLOT_DURATION_MINUTES, STORE_CLOSE_HOUR, STORE_OPEN_HOUR, STORES
from services.db import appointments, engine, utc_now

MAX_DAYS_AHEAD = 90


def store_now() -> datetime:
    """Current time at the stores. The server's own clock is usually UTC."""
    try:
        return datetime.now(ZoneInfo("America/Toronto")).replace(tzinfo=None)
    except ZoneInfoNotFoundError:      # Windows without the tzdata package
        return datetime.now()


def _store_name(store: str) -> str:
    """'Happy Paws Midtown - 456 Yonge Street' / 'midtown' -> 'Happy Paws Midtown', or ''."""
    text = str(store or "").lower()
    for s in STORES:
        if s["name"].lower() in text or s["name"].lower().replace("happy paws ", "") in text:
            return s["name"]
    return ""


def _start(date: str, time: str) -> Optional[str]:
    """'2026-12-19', '3:00 PM' -> '2026-12-19 15:00', or None if unreadable."""
    try:
        return datetime.strptime(f"{date} {time}", "%Y-%m-%d %I:%M %p").strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return None


def _label(minutes: int) -> str:
    hour, minute = divmod(minutes, 60)
    return f"{hour % 12 or 12}:{minute:02d} {'AM' if hour < 12 else 'PM'}"


def split_start(starts_at: str) -> tuple:
    """'2026-12-19 15:00' -> ('2026-12-19', '3:00 PM')"""
    date, clock = starts_at.split(" ")
    return date, _label(int(clock[:2]) * 60 + int(clock[3:]))


def is_valid_slot(store: str, date: str, time: str) -> bool:
    """A real store, inside opening hours, within the booking window."""
    start = _start(date, time)
    if not start or not _store_name(store):
        return False
    when = datetime.strptime(start, "%Y-%m-%d %H:%M")
    minutes = when.hour * 60 + when.minute
    return (STORE_OPEN_HOUR * 60 <= minutes < STORE_CLOSE_HOUR * 60
            and minutes % SLOT_DURATION_MINUTES == 0
            and when <= store_now() + timedelta(days=MAX_DAYS_AHEAD))


def _earliest() -> str:
    return (store_now() + timedelta(hours=APPOINTMENT_ADVANCE_HOURS)).strftime("%Y-%m-%d %H:%M")


def has_enough_notice(date: str, time: str) -> bool:
    """Return True if the slot is at least APPOINTMENT_ADVANCE_HOURS from now."""
    start = _start(date, time)
    return bool(start) and start >= _earliest()


def open_slots(store: str, date: str) -> List[str]:
    """Every time that can be booked at this store on this date, e.g. ['11:00 AM', ...]."""
    times = [_label(m) for m in range(STORE_OPEN_HOUR * 60, STORE_CLOSE_HOUR * 60, SLOT_DURATION_MINUTES)]
    times = [t for t in times if is_valid_slot(store, date, t) and has_enough_notice(date, t)]
    if not times:
        return []
    prefix = f"{_store_name(store)}|{date} "
    with engine.connect() as db:
        taken = set(db.scalars(select(appointments.c.slot).where(appointments.c.slot.startswith(prefix, autoescape=True))))
    return [t for t in times if f"{_store_name(store)}|{_start(date, t)}" not in taken]


def book(store: str, date: str, time: str, payload: dict, source: str = "web") -> Optional[str]:
    """
    Reserve a slot and return the appointment ID, or None if it was just taken.
    Check is_valid_slot() first.
    """
    start = _start(date, time)
    slot = f"{_store_name(store)}|{start}"
    for _ in range(5):
        code = f"APT{secrets.randbelow(100000):05d}"
        try:
            with engine.begin() as db:
                db.execute(insert(appointments).values(
                    code=code, store=_store_name(store), starts_at=start, slot=slot,
                    name=payload.get("name", ""), phone=payload.get("phone", ""), email=payload.get("email", ""),
                    reason=payload.get("reason", ""), source=source, status="booked", note="", created_at=utc_now()))
            return code
        except IntegrityError:
            with engine.connect() as db:
                if db.scalar(select(appointments.c.id).where(appointments.c.slot == slot)):
                    return None
            # otherwise the random ID was already used: try another
    raise RuntimeError("Could not create an appointment ID.")


def move(appointment_id: int, store: str, date: str, time: str) -> bool:
    """Reschedule. Returns False if the new slot is taken."""
    start = _start(date, time)
    try:
        with engine.begin() as db:
            db.execute(update(appointments).where(appointments.c.id == appointment_id).values(
                store=_store_name(store), starts_at=start, slot=f"{_store_name(store)}|{start}"))
        return True
    except IntegrityError:
        return False


def get_store_phone(store_name: str) -> str:
    name = _store_name(store_name)
    return next((s["phone"] for s in STORES if s["name"] == name), STORES[0]["phone"])

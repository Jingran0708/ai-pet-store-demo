"""
services/appointment_service.py
All appointment slot logic in one place.
To replace with a real database, swap the BOOKED_SLOTS dict for DB calls here.
"""
import secrets
import threading
from datetime import datetime, timedelta
from typing import List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from config import APPOINTMENT_ADVANCE_HOURS, SLOT_DURATION_MINUTES, STORE_CLOSE_HOUR, STORE_OPEN_HOUR, STORES

MAX_DAYS_AHEAD = 90

# In-memory store: "StoreName|YYYY-MM-DD|HH:MM AM/PM" → booking dict
BOOKED_SLOTS: dict = {}
_lock = threading.Lock()


def store_now() -> datetime:
    """Current time at the stores. The server's own clock is usually UTC."""
    try:
        return datetime.now(ZoneInfo("America/Toronto")).replace(tzinfo=None)
    except ZoneInfoNotFoundError:      # Windows without the tzdata package
        return datetime.now()


def _slot_time(date: str, time: str) -> datetime:
    return datetime.strptime(f"{date} {time}", "%Y-%m-%d %I:%M %p")


def _slot_key(store: str, date: str, time: str) -> str:
    store_short = store.split(" - ")[0].strip()
    try:                                # "01:00 PM" and "1:00 PM" are the same slot
        slot = _slot_time(date, time)
        date, time = slot.strftime("%Y-%m-%d"), slot.strftime("%I:%M %p")
    except (ValueError, TypeError):
        pass
    return f"{store_short}|{date}|{time}"


def is_valid_slot(store: str, date: str, time: str) -> bool:
    """A real store, inside opening hours, within the booking window."""
    if store.split(" - ")[0].strip() not in {s["name"] for s in STORES}:
        return False
    try:
        slot = _slot_time(date, time)
    except (ValueError, TypeError):
        return False
    minutes = slot.hour * 60 + slot.minute
    return (STORE_OPEN_HOUR * 60 <= minutes < STORE_CLOSE_HOUR * 60
            and minutes % SLOT_DURATION_MINUTES == 0
            and slot <= store_now() + timedelta(days=MAX_DAYS_AHEAD))


def is_available(store: str, date: str, time: str) -> bool:
    return _slot_key(store, date, time) not in BOOKED_SLOTS


def has_enough_notice(date_str: str, time_str: str) -> bool:
    """Return True if the slot is at least APPOINTMENT_ADVANCE_HOURS from now."""
    try:
        return _slot_time(date_str, time_str) >= store_now() + timedelta(hours=APPOINTMENT_ADVANCE_HOURS)
    except (ValueError, TypeError):
        return True  # unparseable (phone agent only): let it through


def open_slots(store: str, date: str) -> List[str]:
    """Every time that can be booked at this store on this date, e.g. ['11:00 AM', ...]."""
    out = []
    for minutes in range(STORE_OPEN_HOUR * 60, STORE_CLOSE_HOUR * 60, SLOT_DURATION_MINUTES):
        hour, minute = divmod(minutes, 60)
        label = f"{hour % 12 or 12}:{minute:02d} {'AM' if hour < 12 else 'PM'}"
        if is_valid_slot(store, date, label) and has_enough_notice(date, label) and is_available(store, date, label):
            out.append(label)
    return out


def book(store: str, date: str, time: str, payload: dict) -> Optional[str]:
    """Reserve a slot and return the appointment ID, or None if it was just taken."""
    with _lock:
        key = _slot_key(store, date, time)
        if key in BOOKED_SLOTS:
            return None
        appt_id = f"APT{secrets.randbelow(100000):05d}"
        BOOKED_SLOTS[key] = {**payload, "appt_id": appt_id}
        return appt_id


def get_store_phone(store_name: str) -> str:
    store_short = store_name.split(" - ")[0].strip()
    for s in STORES:
        if s["name"] == store_short or s["name"] in store_name:
            return s["phone"]
    return "416-555-0101"

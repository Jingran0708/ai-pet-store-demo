"""
services/db.py
Where bookings, orders, inquiries and stock levels are kept.

Set DATABASE_URL to a PostgreSQL address to keep data permanently. Without it, a
local SQLite file is used, which Render deletes every time the site restarts.
"""
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (
    Column, Integer, MetaData, String, Table, Text, create_engine,
)

_LOCAL_FILE = Path(__file__).resolve().parents[1] / "data" / "app.db"


def _make_engine():
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        return create_engine(f"sqlite:///{_LOCAL_FILE.as_posix()}")
    if url.startswith("sqlite"):       # another local file, e.g. for tests
        return create_engine(url)
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    # pre_ping: hosted databases drop idle connections; no prepared statements: poolers don't support them
    return create_engine(url, pool_pre_ping=True, pool_recycle=300, hide_parameters=True,
                         connect_args={"connect_timeout": 10, "prepare_threshold": None})


engine = _make_engine()
PERMANENT = engine.dialect.name != "sqlite"
metadata = MetaData()

appointments = Table(
    "appointments", metadata,
    Column("id", Integer, primary_key=True),
    Column("code", String(20), nullable=False, unique=True),
    Column("store", String(200), nullable=False),
    Column("starts_at", String(16), nullable=False, index=True),   # store time, 'YYYY-MM-DD HH:MM'
    # 'store|starts_at' while the slot is held, empty once cancelled. Unique, so the
    # database itself makes double booking impossible.
    Column("slot", String(220), unique=True),
    Column("name", String(200), nullable=False),
    Column("phone", String(200), nullable=False, default=""),
    Column("email", String(200), nullable=False, default=""),
    Column("reason", Text, nullable=False, default=""),
    Column("source", String(20), nullable=False),                  # web | phone | staff
    Column("status", String(20), nullable=False, default="booked"),  # booked | completed | no_show | cancelled
    Column("note", Text, nullable=False, default=""),
    Column("created_at", String(32), nullable=False),
)

orders = Table(
    "orders", metadata,
    Column("id", Integer, primary_key=True),
    Column("code", String(20), nullable=False, unique=True),
    Column("kind", String(20), nullable=False),                    # product | pet
    Column("lines", Text, nullable=False),                         # JSON [{name, name_zh, qty, price}]
    Column("stock_items", Text, nullable=False),                   # JSON [{sku, qty}], returned if cancelled
    Column("name", String(200), nullable=False),
    Column("phone", String(200), nullable=False),
    Column("email", String(200), nullable=False),
    Column("method", String(20), nullable=False),                  # delivery | pickup
    Column("store", String(200), nullable=False),
    Column("address", Text, nullable=False, default=""),
    Column("scheduled", String(200), nullable=False, default=""),
    Column("total_cents", Integer, nullable=False),
    Column("payment_id", String(200), nullable=False, default=""),  # empty = simulated payment
    Column("status", String(20), nullable=False),                  # paying | new | ready | completed | cancelled
    Column("note", Text, nullable=False, default=""),
    Column("created_at", String(32), nullable=False, index=True),
)

inquiries = Table(
    "inquiries", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(200), nullable=False),
    Column("phone", String(200), nullable=False, default=""),
    Column("email", String(200), nullable=False, default=""),
    Column("message", Text, nullable=False),
    Column("source", String(20), nullable=False),                  # web | phone
    Column("status", String(20), nullable=False, default="open"),  # open | done
    Column("note", Text, nullable=False, default=""),
    Column("created_at", String(32), nullable=False, index=True),
)

# Live copy of each demo store's stock file (see services/inventory/file_store.py)
stock_files = Table(
    "stock_files", metadata,
    Column("name", String(100), primary_key=True),
    Column("content", Text, nullable=False),
)

# Only a hash of the login token is kept, so a leaked database can't be used to sign in
admin_sessions = Table(
    "admin_sessions", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("owner", String(64), nullable=False),                   # hash of the login details it was made with
    Column("expires_at", String(32), nullable=False),
)

# Phone calls in progress, so a restart doesn't lose the conversation (see services/call_store.py)
phone_calls = Table(
    "phone_calls", metadata,
    Column("call_sid", String(64), primary_key=True),
    Column("data", Text, nullable=False),                          # JSON
    Column("updated_at", Integer, nullable=False, index=True),     # unix time
)

metadata.create_all(engine)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

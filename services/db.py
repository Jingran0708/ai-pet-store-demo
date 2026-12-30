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
    Column, Integer, MetaData, String, Table, Text, create_engine, inspect, text,
)

_LOCAL_FILE = Path(__file__).resolve().parents[1] / "data" / "app.db"


def _make_engine():
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        return create_engine(f"sqlite:///{_LOCAL_FILE.as_posix()}")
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
    Column("payment_id", String(200), nullable=False, default=""),  # empty = simulated payment, 'staff' = entered by staff
    Column("status", String(20), nullable=False),                  # paying | new | ready | completed | cancelled
    Column("note", Text, nullable=False, default=""),
    Column("created_at", String(32), nullable=False, index=True),
    # Where the order was placed: agent (WagReply chat) | web (the store's own checkout) | store (in person)
    Column("source", String(20), nullable=False, server_default="agent"),
    Column("demo", Integer, nullable=False, server_default="0"),   # 1 = sample order for presentations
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

metadata.create_all(engine)


def _add_new_columns() -> None:
    """create_all() never changes a table that already exists, so add columns introduced later."""
    have = {c["name"] for c in inspect(engine).get_columns("orders")}
    with engine.begin() as db:
        if "source" not in have:      # every order before this column came from the chat
            db.execute(text("ALTER TABLE orders ADD COLUMN source VARCHAR(20) NOT NULL DEFAULT 'agent'"))
        if "demo" not in have:
            db.execute(text("ALTER TABLE orders ADD COLUMN demo INTEGER NOT NULL DEFAULT 0"))


_add_new_columns()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

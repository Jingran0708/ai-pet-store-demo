"""
Shared helpers for demo adapters that keep their state in small files.
Seed files live in data/inventory/ (committed). The live copy is kept in the
database, so orders don't modify the seeds and stock survives a restart.
"""
import threading
from pathlib import Path

from sqlalchemy import delete, insert, select

from services.db import engine, stock_files

ROOT  = Path(__file__).resolve().parents[2]
LOCK  = threading.RLock()   # one lock for all demo files keeps adjust() atomic
_live: dict = {}            # what is in the database, so reading stock needs no query


def read_live(seed_rel_path: str) -> str:
    seed = ROOT / seed_rel_path
    with LOCK:
        if seed.name not in _live:
            with engine.connect() as db:
                saved = db.scalar(select(stock_files.c.content).where(stock_files.c.name == seed.name))
            _live[seed.name] = saved if saved is not None else seed.read_text(encoding="utf-8")
        return _live[seed.name]


def write_live(seed_rel_path: str, content: str) -> None:
    name = (ROOT / seed_rel_path).name
    with LOCK:
        with engine.begin() as db:
            db.execute(delete(stock_files).where(stock_files.c.name == name))
            db.execute(insert(stock_files).values(name=name, content=content))
        _live[name] = content


def reset_file(seed_rel_path: str) -> None:
    write_live(seed_rel_path, (ROOT / seed_rel_path).read_text(encoding="utf-8"))

"""
services/order_service.py
Saves orders and customer inquiries (services/db.py).
"""
import json
import secrets

from sqlalchemy import delete, insert, update
from sqlalchemy.exc import IntegrityError

from services.db import engine, inquiries, orders, utc_now


def create(lines: list, stock_items: list, total: float, **details) -> str:
    """
    Save an order before the card is charged (status 'paying'), so a charge can never
    happen without a record of it. Returns the order ID.
    """
    for _ in range(5):
        code = f"HP{secrets.randbelow(1000000):06d}"
        try:
            with engine.begin() as db:
                db.execute(insert(orders).values(
                    code=code, lines=json.dumps(lines, ensure_ascii=False), stock_items=json.dumps(stock_items),
                    total_cents=round(total * 100), payment_id="", status="paying", note="",
                    created_at=utc_now(), **details))
            return code
        except IntegrityError:
            continue
    raise RuntimeError("Could not create an order ID.")


def mark_paid(code: str, payment_id: str) -> None:
    with engine.begin() as db:
        db.execute(update(orders).where(orders.c.code == code).values(status="new", payment_id=payment_id))


def discard(code: str) -> None:
    """The payment failed, so there is no order."""
    with engine.begin() as db:
        db.execute(delete(orders).where(orders.c.code == code, orders.c.status == "paying"))


def save_inquiry(name: str, phone: str, email: str, message: str, source: str) -> None:
    with engine.begin() as db:
        db.execute(insert(inquiries).values(
            name=name, phone=phone, email=email, message=message, source=source,
            status="open", note="", created_at=utc_now()))

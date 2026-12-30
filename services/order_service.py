"""
services/order_service.py
Saves orders and customer inquiries (services/db.py).
"""
import json
import random
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from data.loader import cat_breeds, dog_breeds, products
from services.db import engine, inquiries, orders, utc_now
from services.inventory_service import price_lines, store_names
from services.pricing_service import calculate_order

SOURCES = ("agent", "web", "store")

try:
    _STORE_ZONE = ZoneInfo("America/Toronto")
except ZoneInfoNotFoundError:      # Windows without the tzdata package
    _STORE_ZONE = timezone(timedelta(hours=-5))


def store_to_utc(local: datetime) -> str:
    """A store clock time as saved in created_at."""
    return local.replace(tzinfo=_STORE_ZONE).astimezone(timezone.utc).isoformat(timespec="seconds")


def create(lines: list, stock_items: list, total: float, **details) -> str:
    """
    Save an order and return its ID. Card orders are saved before the card is charged
    (status 'paying'), so a charge can never happen without a record of it.
    """
    values = {"payment_id": "", "status": "paying", "note": "", "created_at": utc_now(), **details}
    for _ in range(5):
        code = f"HP{secrets.randbelow(1000000):06d}"
        try:
            with engine.begin() as db:
                db.execute(insert(orders).values(
                    code=code, lines=json.dumps(lines, ensure_ascii=False), stock_items=json.dumps(stock_items),
                    total_cents=round(total * 100), **values))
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


# ── Sales figures ─────────────────────────────────────────────────────────────

def sales(days: int, step: int, today: datetime, store: str = "") -> dict:
    """
    Orders and money per `step` days and order type over the last `days` days, and the
    totals of the same length of time before that. Cancelled and unpaid orders don't count.
    """
    first = datetime(today.year, today.month, today.day) - timedelta(days=days - 1)
    before = first - timedelta(days=days)
    where = [orders.c.created_at >= store_to_utc(before), orders.c.status.not_in(("cancelled", "paying"))]
    if store:
        where.append(orders.c.store == store)
    with engine.connect() as db:
        rows = db.execute(select(orders.c.created_at, orders.c.source, orders.c.total_cents, orders.c.demo).where(*where)).all()

    def empty():
        return {s: {"orders": 0, "cents": 0} for s in SOURCES}
    buckets = [{"date": (first + timedelta(days=i)).strftime("%Y-%m-%d"), **empty()} for i in range(0, days, step)]
    previous, demo = {"orders": 0, "cents": 0}, False
    for created_at, source, cents, is_demo in rows:
        placed = datetime.fromisoformat(created_at).astimezone(_STORE_ZONE).replace(tzinfo=None)
        day = (placed - first).days
        if day >= days:
            continue
        cell = previous if day < 0 else buckets[day // step][source]
        cell["orders"] += 1
        cell["cents"] += cents
        demo = demo or bool(is_demo)
    return {"buckets": buckets, "previous": previous, "demo": demo, "step": step}


# ── Sample orders for presentations ───────────────────────────────────────────

_NAMES = ["Emma Wilson", "陈雨桐", "Liam Tremblay", "Priya Patel", "王浩然", "Olivia Martin", "Noah Kim", "林思远",
          "Sofia Rossi", "Lucas Brown", "周婉清", "Amelia Singh", "Ethan Clarke", "张嘉怡", "Chloe Nguyen", "Mateo Garcia"]
_STREETS = ["Queen St W", "Bloor St E", "College St", "Dundas St W", "King St E", "Bathurst St"]
_DEMO_DAYS = 182      # two 13-week periods, so every chart has something to compare with


def remove_demo() -> int:
    with engine.begin() as db:
        return db.execute(delete(orders).where(orders.c.demo == 1)).rowcount


def add_demo(now: datetime) -> int:
    """Replace the sample orders with a fresh set ending now. Stock and customers are not touched."""
    rnd = random.Random(7)
    with engine.connect() as db:
        used = set(db.scalars(select(orders.c.code)))
    skus = list(products())
    breeds = list(cat_breeds().items()) + list(dog_breeds().items())
    rows = []
    for back in range(_DEMO_DAYS):
        date = now - timedelta(days=back)
        for _ in range(rnd.choice((1, 1, 2, 2, 3)) + (rnd.choice((1, 2)) if date.weekday() >= 5 else 0)):
            placed = date.replace(hour=rnd.randint(11, 19), minute=rnd.randint(0, 59), second=0, microsecond=0)
            source = rnd.choices(SOURCES, (35, 25, 40))[0]
            is_pet = source != "web" and rnd.random() < 0.05
            method = "pickup" if source == "store" else rnd.choice(("pickup", "delivery"))
            items = [{"sku": s, "qty": rnd.choice((1, 1, 1, 2))} for s in rnd.sample(skus, rnd.choice((1, 1, 2, 3)))]
            name, status, number = rnd.choice(_NAMES), "completed", rnd.randint(100, 199)
            street, chance = f"{rnd.randint(10, 990)} {rnd.choice(_STREETS)}, Toronto", rnd.random()
            pet = rnd.choice(breeds)
            if placed > now:
                continue
            lines = [{"name": l["name"], "name_zh": l["name_zh"], "qty": l["qty"], "price": l["line_total"]} for l in price_lines(items)]
            price = 0.0
            if is_pet:
                price = float(round((pet[1]["price_min"] + pet[1]["price_max"]) / 2, -1))
                lines = [{"name": pet[0], "name_zh": pet[1].get("name_zh", ""), "qty": 1, "price": price}] + lines[:1]
            total = calculate_order(sum(l["price"] for l in lines), [], method, is_pet=is_pet)["total"]
            if chance < 0.04:
                status = "cancelled"
            elif source != "store" and back < 3:
                status = "new" if back == 0 or chance < 0.4 else "ready"
            code = ""
            while not code or code in used:
                code = f"HP{secrets.randbelow(1000000):06d}"
            used.add(code)
            rows.append({
                "code": code, "kind": "pet" if is_pet else "product", "lines": json.dumps(lines, ensure_ascii=False),
                "stock_items": "[]", "name": name, "phone": f"416-555-0{number}", "email": f"customer{number}@example.com",
                "method": method, "store": rnd.choice(store_names()), "address": street if method == "delivery" else "",
                "scheduled": "", "total_cents": round(total * 100), "payment_id": "", "status": status, "note": "",
                "created_at": store_to_utc(placed), "source": source, "demo": 1})
    with engine.begin() as db:
        db.execute(delete(orders).where(orders.c.demo == 1))
        db.execute(insert(orders), rows)
    return len(rows)


# ── Inquiries ─────────────────────────────────────────────────────────────────

def save_inquiry(name: str, phone: str, email: str, message: str, source: str) -> None:
    with engine.begin() as db:
        db.execute(insert(inquiries).values(
            name=name, phone=phone, email=email, message=message, source=source,
            status="open", note="", created_at=utc_now()))

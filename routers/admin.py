"""
routers/admin.py
The store owner's dashboard: GET /admin (the page) and /admin/api/... (its data).

Sign-in details come from the ADMIN_EMAIL and ADMIN_PASSWORD environment variables.
Until both are set (password of at least 10 characters), nobody can sign in.
Changing either one signs everybody out.
"""
import hashlib
import json
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy import delete, func, insert, or_, select, update

from config import HST_RATE
from data.loader import products
from services import appointment_service as appt_svc
from services import inventory_service as inv
from services import order_service
from services.db import PERMANENT, admin_sessions, appointments, engine, inquiries, orders, utc_now
from services.email_service import send_appointment_update
from services.guard import field, json_body, rate_limit, valid_email
from services.pricing_service import calculate_order

router = APIRouter(prefix="/admin")

COOKIE = "hp_admin"
SESSION_HOURS = 12
PAGE_SIZE = 200
LOW_STOCK = 3


# ── Sign-in ───────────────────────────────────────────────────────────────────

def _credentials() -> tuple:
    email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("ADMIN_PASSWORD", "")
    return (email, password) if email and len(password) >= 10 else ("", "")


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _owner() -> str:
    return _hash("\n".join(_credentials()))


def signed_in(request: Request) -> None:
    """Route dependency: a valid session, and for changes proof that our own page sent them."""
    if request.method != "GET" and request.headers.get("x-admin-request") != "1":
        raise HTTPException(403, "Forbidden")
    token = request.cookies.get(COOKIE, "")
    if token and _credentials()[0]:
        with engine.connect() as db:
            if db.scalar(select(admin_sessions.c.token_hash).where(
                    admin_sessions.c.token_hash == _hash(token),
                    admin_sessions.c.owner == _owner(),
                    admin_sessions.c.expires_at > utc_now())):
                return
    raise HTTPException(401, "Please sign in.")


@router.get("")
def page():
    return FileResponse("static/admin/index.html")


@router.post("/api/login", dependencies=[Depends(rate_limit("login", 6, 600))])
async def login(request: Request, response: Response):
    body = await json_body(request)
    email, password = _credentials()
    if not email:
        raise HTTPException(503, "Sign-in is not set up yet. Set ADMIN_EMAIL and ADMIN_PASSWORD on the server.")
    given_email = field(body, "email").lower()
    given_password = body.get("password") if isinstance(body.get("password"), str) else ""
    ok = secrets.compare_digest(given_email.encode(), email.encode())
    ok = secrets.compare_digest(given_password.encode("utf-8", "replace"), password.encode("utf-8", "replace")) and ok
    if not ok:
        raise HTTPException(401, "Wrong email or password.")

    token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)).isoformat(timespec="seconds")

    def save():
        with engine.begin() as db:
            db.execute(delete(admin_sessions).where(admin_sessions.c.expires_at <= utc_now()))
            db.execute(insert(admin_sessions).values(token_hash=_hash(token), owner=_owner(), expires_at=expires))
    await run_in_threadpool(save)

    https = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip() == "https"
    response.set_cookie(COOKIE, token, max_age=SESSION_HOURS * 3600, path="/admin",
                        httponly=True, secure=https, samesite="strict")
    return {"ok": True}


@router.post("/api/logout", dependencies=[Depends(signed_in)])
def logout(request: Request, response: Response):
    with engine.begin() as db:
        db.execute(delete(admin_sessions).where(admin_sessions.c.token_hash == _hash(request.cookies[COOKIE])))
    response.delete_cookie(COOKIE, path="/admin")
    return {"ok": True}


api = APIRouter(prefix="/api", dependencies=[Depends(signed_in)])


# ── Shared helpers ────────────────────────────────────────────────────────────

def _search(table, q: str, columns: tuple):
    return or_(*(func.lower(table.c[c]).contains(q.lower(), autoescape=True) for c in columns))


def _list(table, where: list, order_by) -> dict:
    with engine.connect() as db:
        total = db.scalar(select(func.count()).select_from(table).where(*where))
        rows = db.execute(select(table).where(*where).order_by(*order_by).limit(PAGE_SIZE)).mappings().all()
    return {"total": total, "rows": [dict(r) for r in rows]}


def _get(table, row_id: int) -> dict:
    with engine.connect() as db:
        row = db.execute(select(table).where(table.c.id == row_id)).mappings().first()
    if not row:
        raise HTTPException(404, "Not found.")
    return dict(row)


def _change(table, row: dict, values: dict) -> None:
    """Save changes, unless someone else changed the status in the meantime."""
    with engine.begin() as db:
        done = db.execute(update(table).where(table.c.id == row["id"], table.c.status == row["status"]).values(**values))
    if not done.rowcount:
        raise HTTPException(409, "This was just changed somewhere else. Please refresh.")


def _now_key() -> str:
    return appt_svc.store_now().strftime("%Y-%m-%d %H:%M")


# ── Overview ──────────────────────────────────────────────────────────────────

@api.get("/overview")
def overview():
    today = _now_key()[:10]
    with engine.connect() as db:
        def count(table, *where):
            return db.scalar(select(func.count()).select_from(table).where(*where))
        data = {
            "today": count(appointments, appointments.c.status == "booked", appointments.c.starts_at.startswith(today)),
            "upcoming": count(appointments, appointments.c.status == "booked", appointments.c.starts_at >= _now_key()),
            "new_orders": count(orders, orders.c.status == "new"),
            "open_inquiries": count(inquiries, inquiries.c.status == "open"),
        }
    week = order_service.sales(7, 1, appt_svc.store_now())["buckets"]
    data["week_orders"] = sum(day[s]["orders"] for day in week for s in order_service.SOURCES)
    data["low_stock"] = sum(1 for levels in inv.all_levels().values()
                            for sku, qty in levels.items() if sku in products() and qty <= LOW_STOCK)
    return {**data, "date": today, "permanent": PERMANENT, "stores": inv.store_names()}


# ── Appointments ──────────────────────────────────────────────────────────────

def _appointment(row: dict) -> dict:
    row = {k: v for k, v in row.items() if k != "slot"}
    row["date"], row["time"] = appt_svc.split_start(row["starts_at"])
    return row


@api.get("/appointments")
def list_appointments(view: str = "upcoming", store: str = "", q: str = ""):
    t = appointments
    today = _now_key()[:10]
    where = {
        "today": [t.c.starts_at.startswith(today), t.c.status != "cancelled"],
        "upcoming": [t.c.starts_at >= today, t.c.status == "booked"],
        "past": [t.c.starts_at < _now_key(), t.c.status != "cancelled"],
        "cancelled": [t.c.status == "cancelled"],
    }.get(view, [])
    if store:
        where.append(t.c.store == store)
    if q.strip():
        where.append(_search(t, q.strip()[:100], ("name", "phone", "email", "code", "reason")))
    soonest_first = view in ("today", "upcoming")
    found = _list(t, where, [t.c.starts_at.asc() if soonest_first else t.c.starts_at.desc(), t.c.id])
    return {**found, "rows": [_appointment(r) for r in found["rows"]]}


@api.post("/appointments")
async def add_appointment(request: Request):
    """A booking the store takes itself, e.g. a walk-in. The 2-hour notice rule doesn't apply."""
    body = await json_body(request)
    name, phone, email, store, date, time = (
        field(body, k) for k in ("name", "phone", "email", "store", "date", "time"))
    if not name or (email and not valid_email(email)):
        raise HTTPException(400, "Please enter a name, and a valid email if you add one.")
    if not appt_svc.is_valid_slot(store, date, time) or date < _now_key()[:10]:
        raise HTTPException(400, "Please choose a store, date and time from the list.")
    code = await run_in_threadpool(appt_svc.book, store, date, time, {
        "name": name, "phone": phone, "email": email, "reason": field(body, "reason", 500)}, "staff")
    if not code:
        raise HTTPException(409, "That time slot is already taken. Please choose a different time.")
    return {"code": code}


@api.patch("/appointments/{row_id}")
async def change_appointment(row_id: int, request: Request):
    body = await json_body(request)
    return await run_in_threadpool(_change_appointment, row_id, body)


def _change_appointment(row_id: int, body: dict) -> dict:
    row = _get(appointments, row_id)
    email_status = ""

    if "note" in body:
        _change(appointments, row, {"note": field(body, "note", 2000)})

    if body.get("date"):           # reschedule
        store, date, time = field(body, "store") or row["store"], field(body, "date"), field(body, "time")
        if row["status"] != "booked":
            raise HTTPException(400, "Only a booked appointment can be moved.")
        if not appt_svc.is_valid_slot(store, date, time) or date < _now_key()[:10]:
            raise HTTPException(400, "Please choose a store, date and time from the list.")
        if not appt_svc.move(row_id, store, date, time):
            raise HTTPException(409, "That time slot is already taken. Please choose a different time.")
        if body.get("notify"):
            email_status = send_appointment_update(_appointment(_get(appointments, row_id)), "moved")

    status = field(body, "status")
    if status and status != row["status"]:
        if status not in ("booked", "completed", "no_show", "cancelled") or row["status"] == "cancelled":
            raise HTTPException(400, "This change isn't possible.")
        values = {"status": status}
        if status == "cancelled":
            values["slot"] = None      # lets someone else book this time
        _change(appointments, row, values)
        if status == "cancelled" and body.get("notify"):
            email_status = send_appointment_update(_appointment(row), "cancelled")

    return {"row": _appointment(_get(appointments, row_id)), "email_status": email_status}


# ── Orders ────────────────────────────────────────────────────────────────────

def _order(row: dict) -> dict:
    row = {k: v for k, v in row.items() if k != "stock_items"}
    return {**row, "lines": json.loads(row["lines"])}


_ORDER_STEPS = {
    "new": {"ready", "completed", "cancelled"},
    "ready": {"new", "completed", "cancelled"},
    "completed": {"ready"},
    "paying": {"cancelled"},       # the server stopped during payment: check Square first
    "cancelled": set(),
}


@api.get("/orders")
def list_orders(view: str = "open", store: str = "", q: str = "", source: str = ""):
    t = orders
    where = {
        "open": [t.c.status.in_(("paying", "new", "ready"))],
        "completed": [t.c.status == "completed"],
        "cancelled": [t.c.status == "cancelled"],
    }.get(view, [])
    if store:
        where.append(t.c.store == store)
    if q.strip():
        where.append(_search(t, q.strip()[:100], ("name", "phone", "email", "code", "lines", "address")))
    if source:
        where.append(t.c.source == source)
    found = _list(t, where, [t.c.created_at.desc(), t.c.id.desc()])
    return {**found, "rows": [_order(r) for r in found["rows"]]}


@api.post("/orders")
async def add_order(request: Request):
    """An order staff enter themselves, usually a sale in the store."""
    body = await json_body(request)
    return await run_in_threadpool(_add_order, body)


def _add_order(body: dict) -> dict:
    name, phone, email, store, date, source = (
        field(body, k) for k in ("name", "phone", "email", "store", "date", "source"))
    now = appt_svc.store_now()
    try:
        day = datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        day = None
    if store not in inv.store_names() or source not in order_service.SOURCES or not day or not (
            now - timedelta(days=3 * 366) < day <= now):
        raise HTTPException(400, "Please choose a store, order type and a date that isn't in the future.")
    if email and not valid_email(email):
        raise HTTPException(400, "Please enter a valid email address.")

    lines, wanted = [], {}
    for item in (body["items"] if isinstance(body.get("items"), list) else [])[:20]:
        item = item if isinstance(item, dict) else {}
        qty, sku, label, price = item.get("qty"), field(item, "sku"), field(item, "name"), item.get("price")
        if type(qty) is not int or not 1 <= qty <= 99:
            raise HTTPException(400, "Please check the items, quantities and prices.")
        if sku in products():
            wanted[sku] = wanted.get(sku, 0) + qty
            lines += [{"name": l["name"], "name_zh": l["name_zh"], "qty": qty, "price": l["line_total"]}
                      for l in inv.price_lines([{"sku": sku, "qty": qty}])]
        elif label and type(price) in (int, float) and 0 < price <= 20000:      # a pet, a service, ...
            lines.append({"name": label, "qty": qty, "price": round(price * qty, 2)})
        else:
            raise HTTPException(400, "Please check the items, quantities and prices.")
    if not lines:
        raise HTTPException(400, "Please check the items, quantities and prices.")

    stock_items = [{"sku": s, "qty": n} for s, n in wanted.items()] if body.get("deduct") is True else []
    try:
        inv.reserve(store, stock_items)
    except inv.InsufficientStock:
        raise HTTPException(409, "This store doesn't have enough stock for these items.")
    try:
        code = order_service.create(
            lines, stock_items, calculate_order(sum(l["price"] for l in lines), [], "pickup")["total"],
            kind="product", name=name or "Walk-in", phone=phone, email=email, method="pickup", store=store,
            address="", scheduled="", source=source, payment_id="staff",
            status="new" if body.get("status") == "new" else "completed", note=field(body, "note", 2000),
            created_at=utc_now() if day.date() == now.date() else order_service.store_to_utc(day.replace(hour=12)))
    except Exception:
        inv.release(store, stock_items)
        raise
    return {"code": code}


@api.post("/orders/demo")
def add_demo_orders():
    return {"count": order_service.add_demo(appt_svc.store_now())}


@api.delete("/orders/demo")
def remove_demo_orders():
    return {"count": order_service.remove_demo()}


@api.patch("/orders/{row_id}")
async def change_order(row_id: int, request: Request):
    body = await json_body(request)
    return await run_in_threadpool(_change_order, row_id, body)


def _change_order(row_id: int, body: dict) -> dict:
    row = _get(orders, row_id)
    if "note" in body:
        _change(orders, row, {"note": field(body, "note", 2000)})
    if "source" in body:
        if body["source"] not in order_service.SOURCES:
            raise HTTPException(400, "This change isn't possible.")
        _change(orders, row, {"source": body["source"]})
    status = field(body, "status")
    if status and status != row["status"]:
        if status not in _ORDER_STEPS[row["status"]]:
            raise HTTPException(400, "This change isn't possible.")
        _change(orders, row, {"status": status})
        if status == "cancelled":
            inv.release(row["store"], json.loads(row["stock_items"]))
    return {"row": _order(_get(orders, row_id))}


# ── Sales ─────────────────────────────────────────────────────────────────────

@api.get("/sales")
def sales(days: int = 30, store: str = ""):
    if days not in (7, 30, 91):
        raise HTTPException(400, "Invalid request.")
    return order_service.sales(days, 7 if days == 91 else 1, appt_svc.store_now(), store)


# ── Inquiries ─────────────────────────────────────────────────────────────────

@api.get("/inquiries")
def list_inquiries(view: str = "open", q: str = ""):
    t = inquiries
    where = [t.c.status == view] if view in ("open", "done") else []
    if q.strip():
        where.append(_search(t, q.strip()[:100], ("name", "phone", "email", "message")))
    return _list(t, where, [t.c.created_at.desc(), t.c.id.desc()])


@api.patch("/inquiries/{row_id}")
async def change_inquiry(row_id: int, request: Request):
    body = await json_body(request)
    row = await run_in_threadpool(_get, inquiries, row_id)
    values = {}
    if "note" in body:
        values["note"] = field(body, "note", 2000)
    if body.get("status") in ("open", "done"):
        values["status"] = body["status"]
    if values:
        await run_in_threadpool(_change, inquiries, row, values)
    return {"row": await run_in_threadpool(_get, inquiries, row_id)}


# ── Stock ─────────────────────────────────────────────────────────────────────

@api.get("/inventory")
def stock():
    levels = inv.all_levels()
    return {
        "stores": list(levels),
        "low": LOW_STOCK,
        "tax_rate": HST_RATE,
        "products": [
            {"sku": sku, "name": p["name"], "name_zh": p.get("name_zh", ""), "price": p["price"],
             "category": p["category"], "stock": {s: lv.get(sku) for s, lv in levels.items()}}
            for sku, p in products().items()
        ],
    }


@api.put("/inventory")
async def set_stock(request: Request):
    body = await json_body(request)
    store, sku, qty, was = field(body, "store"), field(body, "sku"), body.get("qty"), body.get("was")
    if type(qty) is not int or not 0 <= qty <= 9999:
        raise HTTPException(400, "Please enter a whole number from 0 to 9999.")
    if store not in inv.store_names() or sku not in products():
        raise HTTPException(404, "Not found.")

    def save() -> bool:
        return inv.set_level(store, sku, qty, was)
    if not await run_in_threadpool(save):
        raise HTTPException(409, "The stock just changed, probably because of an order. Please check the new number.")
    return {"ok": True}


router.include_router(api)

"""
routers/orders.py
GET  /square-config — public Square IDs for the Web Payments SDK.
POST /order — price on the server, reserve stock, charge via Square, send confirmation.

Prices are NEVER taken from the client:
  - products and food add-ons: catalogue price (data/json/products.json)
  - pets: the agreed price must sit inside the breed's price range
Order of operations: validate + price -> reserve stock -> save the order -> charge
-> (remove the order and release stock if the charge fails) -> email.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from data.loader import cat_breeds, dog_breeds, get_store_phone
from services import inventory_service as inv
from services import order_service
from services.pricing_service import calculate_order
from services.email_service import send_order_confirmation
from services.guard import field, json_body, rate_limit, valid_email
from services.payment_service import create_payment
from config import SQUARE_ENABLED, SQUARE_APPLICATION_ID, SQUARE_LOCATION_ID, SQUARE_ENVIRONMENT

router = APIRouter()


@router.get("/square-config")
def square_config():
    return {
        "enabled":        SQUARE_ENABLED,
        "application_id": SQUARE_APPLICATION_ID if SQUARE_ENABLED else "",
        "location_id":    SQUARE_LOCATION_ID if SQUARE_ENABLED else "",
        "environment":    SQUARE_ENVIRONMENT,
    }


def _fail(msg: str) -> dict:
    return {"success": False, "error": msg}


def _find_breed(description: str) -> Optional[dict]:
    text = (description or "").lower()
    for breeds in (cat_breeds(), dog_breeds()):
        for name, b in breeds.items():
            names = [name.lower(), b.get("name_zh", ""), *b.get("aliases_zh", [])]
            if any(n and n in text for n in names):
                return {"name": name, **b}
    return None


def _pick_store(items: List[dict], method: str, pickup_store: str) -> (Optional[str], str):
    """Return (store, error). Pickup: the chosen store must have the items.
    Delivery: ship from the first store that has everything."""
    able = inv.stores_that_can_fulfil(items) if items else inv.store_names()
    if method == "pickup":
        store = inv.match_store(pickup_store)
        if not store:
            return None, "Please choose a pickup store."
        if store not in able:
            others = ", ".join(s.replace("Happy Paws ", "") for s in able) or "none of our stores"
            return None, f"Sorry, {store} doesn't have everything in stock right now. Available at: {others}."
        return store, ""
    if not able:
        return None, "Sorry, no single store has all of these items in stock right now."
    return able[0], ""


@router.post("/order", dependencies=[Depends(rate_limit("order", 8, 600))])
async def place_order(request: Request):
    body = await json_body(request)

    kind          = body.get("kind", "product")       # "product" | "pet"
    name, phone, email = (field(body, k) for k in ("name", "phone", "email"))
    method        = body.get("method", "delivery")
    address, pickup_store, pickup_time, delivery_time = (
        field(body, k, 300) for k in ("address", "pickup_store", "pickup_time", "delivery_time"))
    source_id     = body.get("source_id", "")
    is_gta        = bool(body.get("is_gta", True))

    if method not in ("delivery", "pickup"):
        return _fail("Please choose delivery or pickup.")
    if not (name and phone and email):
        return _fail("Please fill in your name, phone and email.")
    if not valid_email(email):
        return _fail("Please enter a valid email address.")

    # ── 1. Price on the server ────────────────────────────────────────────────
    if kind == "pet":
        description = field(body, "item", 300)
        breed = _find_breed(description)
        try:
            pet_price = float(body.get("item_price", 0))
        except (TypeError, ValueError):
            pet_price = 0
        if not breed:
            return _fail("Sorry, we couldn't verify this pet. Please ask our agent to restart the checkout.")
        if not (breed["price_min"] <= pet_price <= breed["price_max"]):
            return _fail(f"The price for this {breed['name']} couldn't be verified. Please contact the store.")
        stock_items, bad = inv.parse_items([{"sku": a.get("sku"), "qty": 1} for a in body.get("addons", [])])
        if bad:
            return _fail("Some add-on items are no longer available.")
        addon_lines = inv.price_lines(stock_items)
        pricing = calculate_order(
            pet_price, [{"price": l["line_total"]} for l in addon_lines], method, is_pet=True, is_gta=is_gta,
        )
        item_label, item_price = description, pet_price
        saved_lines = [{"name": description, "qty": 1, "price": pet_price}] + [
            {"name": l["name"], "name_zh": l["name_zh"], "qty": l["qty"], "price": l["line_total"]} for l in addon_lines]
        extra_lines = [{"name": l["name"], "price": f"{l['line_total']:.2f}"} for l in addon_lines]
    else:
        stock_items, bad = inv.parse_items(body.get("items", []))
        if bad or not stock_items:
            return _fail("Sorry, some items in your order couldn't be found.")
        q = inv.quote_products(stock_items, method)
        pricing = {k: q[k] for k in ("subtotal", "tax", "delivery_fee", "total")}
        lines = q["lines"]
        saved_lines = [{"name": l["name"], "name_zh": l["name_zh"], "qty": l["qty"], "price": l["line_total"]} for l in lines]
        item_label = f"{lines[0]['name']} x{lines[0]['qty']}"
        item_price = lines[0]["line_total"]
        extra_lines = [{"name": f"{l['name']} x{l['qty']}", "price": f"{l['line_total']:.2f}"} for l in lines[1:]]

    # ── 2. Pick the fulfilling store and reserve stock ────────────────────────
    store, err = _pick_store(stock_items, method, pickup_store)
    if err:
        return _fail(err)
    try:
        await run_in_threadpool(inv.reserve, store, stock_items)
    except inv.InsufficientStock:
        return _fail("Sorry, an item just sold out at that store. Please refresh and try again.")

    # ── 3. Charge ─────────────────────────────────────────────────────────────
    if SQUARE_ENABLED and not source_id:
        await run_in_threadpool(inv.release, store, stock_items)
        return _fail("Missing card information.")
    try:
        order_id = await run_in_threadpool(
            order_service.create, saved_lines, stock_items, pricing["total"],
            source="agent" if body.get("source") == "agent" else "web",      # the chat says so itself
            kind="pet" if kind == "pet" else "product", name=name, phone=phone, email=email, method=method, store=store,
            address=address if method == "delivery" else "", scheduled=pickup_time if method == "pickup" else delivery_time)
    except Exception:
        await run_in_threadpool(inv.release, store, stock_items)
        raise
    card_last4 = "1111"   # simulated payment: the page only accepts the demo card
    payment_id = ""
    if SQUARE_ENABLED:
        payment = await create_payment(
            source_id=source_id, amount=pricing["total"],
            note=f"Happy Paws {order_id}: {item_label}", buyer_email=email,
        )
        if not payment["success"]:
            await run_in_threadpool(order_service.discard, order_id)
            await run_in_threadpool(inv.release, store, stock_items)
            return _fail(payment["error"])
        card_last4 = payment["card_last4"]
        payment_id = payment["payment_id"]

    await run_in_threadpool(order_service.mark_paid, order_id, payment_id)

    # ── 4. Confirm ────────────────────────────────────────────────────────────
    email_status = await run_in_threadpool(
        send_order_confirmation,
        name=name, email=email, phone=phone, order_id=order_id,
        item=item_label, item_price=item_price, addons=extra_lines,
        tax=pricing["tax"], delivery_fee=pricing["delivery_fee"], total=pricing["total"],
        card_last4=card_last4, method=method,
        address=address, pickup_store=store if method == "pickup" else "",
        pickup_time=pickup_time, delivery_time=delivery_time, delivery_from_store=store,
        store_phone=get_store_phone(store), is_pet=(kind == "pet"),
        simulated_payment=not (SQUARE_ENABLED and SQUARE_ENVIRONMENT == "production"),
    )

    return {
        "success":      True,
        "order_id":     order_id,
        "payment_id":   payment_id,
        "demo_mode":    not SQUARE_ENABLED,
        "store":        store,
        "subtotal":     pricing["subtotal"],
        "tax":          pricing["tax"],
        "delivery_fee": pricing["delivery_fee"],
        "total":        pricing["total"],
        "email_status": email_status,
    }

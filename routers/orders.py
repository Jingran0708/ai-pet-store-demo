"""
routers/orders.py
GET  /square-config — public Square IDs for the Web Payments SDK.
POST /order — calculate pricing, charge via Square, send confirmation email.
"""
from fastapi import APIRouter, Request
from services.pricing_service import calculate_order, make_order_id
from services.email_service import send_order_confirmation
from services.payment_service import create_payment
from config import (
    STORES, SQUARE_ENABLED, SQUARE_APPLICATION_ID, SQUARE_LOCATION_ID, SQUARE_ENVIRONMENT,
)

router = APIRouter()


def _store_phone(store_name: str) -> str:
    for s in STORES:
        if s["name"] in store_name:
            return s["phone"]
    return "416-555-0101"


@router.get("/square-config")
def square_config():
    return {
        "enabled":        SQUARE_ENABLED,
        "application_id": SQUARE_APPLICATION_ID if SQUARE_ENABLED else "",
        "location_id":    SQUARE_LOCATION_ID if SQUARE_ENABLED else "",
        "environment":    SQUARE_ENVIRONMENT,
    }


@router.post("/order")
async def place_order(request: Request):
    body = await request.json()

    name                = body.get("name", "")
    phone               = body.get("phone", "")
    email               = body.get("email", "")
    item                = body.get("item", "")
    item_price          = float(body.get("item_price", 0) or 0)
    addons              = body.get("addons", [])
    method              = body.get("method", "delivery")
    address             = body.get("address", "")
    pickup_store        = body.get("pickup_store", "")
    pickup_time         = body.get("pickup_time", "")
    delivery_time       = body.get("delivery_time", "")
    delivery_from_store = body.get("delivery_from_store", "Happy Paws Downtown")
    source_id           = body.get("source_id", "")
    is_pet              = body.get("is_pet", False)
    is_gta              = body.get("is_gta", True)

    pricing  = calculate_order(item_price, addons, method, is_pet, is_gta)
    order_id = make_order_id(email, item)
    card_last4 = "****"
    payment_id = ""

    # Charge the server-calculated total (never trust a client-sent total)
    if SQUARE_ENABLED:
        if not source_id:
            return {"success": False, "error": "Missing card information."}
        payment = await create_payment(
            source_id=source_id, amount=pricing["total"],
            note=f"Happy Paws {order_id}: {item}", buyer_email=email,
        )
        if not payment["success"]:
            return {"success": False, "error": payment["error"]}
        card_last4 = payment["card_last4"]
        payment_id = payment["payment_id"]

    email_status = send_order_confirmation(
        name=name, email=email, order_id=order_id,
        item=item, item_price=item_price, addons=addons,
        tax=pricing["tax"], delivery_fee=pricing["delivery_fee"], total=pricing["total"],
        card_last4=card_last4, method=method,
        address=address, pickup_store=pickup_store, pickup_time=pickup_time,
        delivery_time=delivery_time, delivery_from_store=delivery_from_store,
        store_phone=_store_phone(delivery_from_store), is_pet=is_pet,
    )

    return {
        "success":      True,
        "order_id":     order_id,
        "payment_id":   payment_id,
        "demo_mode":    not SQUARE_ENABLED,
        "total":        pricing["total"],
        "tax":          pricing["tax"],
        "delivery_fee": pricing["delivery_fee"],
        "email_status": email_status,
    }

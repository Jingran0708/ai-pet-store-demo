"""
routers/inventory.py
POST /quote           — server-side price + availability for a product order
GET  /starter-food    — food suggested at pet checkout, priced from the catalogue
GET  /inventory       — stock of every product at every store (demo / staff view)
POST /inventory/reset — restore demo stock levels (needs ADMIN_TOKEN, sent as X-Admin-Token)
"""
import os
import secrets

from fastapi import APIRouter, HTTPException, Request
from data.loader import products, starter_food
from services import inventory_service as inv
from services.guard import json_body

router = APIRouter()


@router.post("/quote")
async def quote(request: Request):
    body   = await json_body(request)
    method = body.get("method", "delivery")
    items, bad = inv.parse_items(body.get("items", ""))
    if bad or not items:
        return {"success": False, "error": "Sorry, I couldn't match some items: " + ", ".join(bad or ["(none)"])}
    q = inv.quote_products(items, method)
    return {"success": True, "items": items, **q}


@router.get("/starter-food")
def get_starter_food(pet_type: str = "cat"):
    cat = products()
    out = []
    for f in starter_food().get(pet_type, []):
        sku = f["sku"]
        if sku in cat:
            stores = [store for store, qty in inv.stock_by_store(sku).items() if qty > 0]
            out.append({"sku": sku, "name": cat[sku]["name"], "name_zh": cat[sku]["name_zh"], "price": cat[sku]["price"], "in_stock": bool(stores), "stores": stores})
    return {"items": out}


@router.get("/inventory")
def get_inventory():
    levels = inv.all_levels()
    return {
        "stores": list(levels.keys()),
        "products": [
            {"sku": sku, "name": p["name"], "price": p["price"],
             "stock": {store: lv.get(sku, 0) for store, lv in levels.items()}}
            for sku, p in products().items()
        ],
    }


@router.post("/inventory/reset")
def reset_inventory(request: Request):
    token = os.getenv("ADMIN_TOKEN", "").strip()
    given = request.headers.get("x-admin-token", "")
    if not token or not secrets.compare_digest(given.encode(), token.encode()):
        raise HTTPException(status_code=404, detail="Not Found")
    inv.reset_all()
    return {"success": True}

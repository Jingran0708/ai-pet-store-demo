"""
routers/widget.py
The embeddable chat widget, and a sample pet store site that shows it in use.

GET /widget.js      — loader script that other websites include (one <script> tag)
GET /widget         — the chat page, shown inside the widget's iframe
GET /widget-config  — public settings for the chat page (product brand)
GET /demo           — sample pet store website with the widget embedded
GET /demo-data      — breeds, products and stores shown on the sample site
"""
from fastapi import APIRouter
from fastapi.responses import FileResponse
from config import BRAND_NAME
from data.loader import cat_breeds, dog_breeds, get_appointment_policy, products, stores
from services import inventory_service as inv

router = APIRouter()

_DEMO_BREEDS = ["Ragdoll", "Golden Retriever", "British Shorthair", "Cavalier King Charles"]
_DEMO_SKUS = ["CAT005", "DOG004", "ACC001", "ACC003"]


@router.get("/widget.js")
def widget_script():
    return FileResponse("static/widget.js", media_type="application/javascript")


@router.get("/widget")
def widget_page():
    return FileResponse("static/index.html")


@router.get("/widget-config")
def widget_config():
    return {"brand": BRAND_NAME}


@router.get("/demo")
def demo_site():
    return FileResponse("static/demo.html")


@router.get("/demo-data")
def demo_data():
    """Read from the same files the AI uses, so the site and the chat never disagree."""
    breeds = {**cat_breeds(), **dog_breeds()}
    catalogue = products()
    return {
        "breeds": [
            {"name": n, "price_min": breeds[n]["price_min"], "price_max": breeds[n]["price_max"],
             "description": breeds[n]["description"],
             "name_zh": breeds[n]["name_zh"], "description_zh": breeds[n]["description_zh"]}
            for n in _DEMO_BREEDS if n in breeds
        ],
        "products": [
            {"name": catalogue[s]["name"], "name_zh": catalogue[s]["name_zh"], "price": catalogue[s]["price"],
             "in_stock": sum(inv.stock_by_store(s).values()) > 0}
            for s in _DEMO_SKUS if s in catalogue
        ],
        "stores": stores(),
        "open_hour": get_appointment_policy()["open_hour"],
        "close_hour": get_appointment_policy()["close_hour"],
    }

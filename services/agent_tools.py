"""
services/agent_tools.py
Functions the chat agent can call (OpenAI tool calling) to look up live
products, prices and per-store stock instead of relying on a static list.
"""
from data.loader import products
from services import inventory_service as inv

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_products",
            "description": (
                "Search the Happy Paws catalogue. Returns matching products with SKU, name, price "
                "and current stock at each store. Use it before naming any product, price or stock level. "
                "Use an empty query with a category to list everything in that category. "
                "Food and accessories only: live cats and dogs are NOT in it, so never use it to check pets."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "English words from the product name, e.g. 'royal canin kitten' (translate Chinese requests first)"},
                    "category": {"type": "string", "enum": ["", "cat_food", "dog_food", "accessory"]},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_stock",
            "description": "Current stock of specific SKUs at each Happy Paws store.",
            "parameters": {
                "type": "object",
                "properties": {"skus": {"type": "array", "items": {"type": "string"}}},
                "required": ["skus"],
            },
        },
    },
]


def _short(store: str) -> str:
    return store.replace("Happy Paws ", "")


def search_products(query: str = "", category: str = "") -> dict:
    found = inv.search_products(query, category or "")
    return {"results": [
        {"sku": p["sku"], "name": p["name"], "name_zh": p["name_zh"], "price": p["price"],
         "stock": {_short(s): q for s, q in p["stock_by_store"].items()}}
        for p in found
    ]} if found else {"results": [], "note": "No matching food or accessories. Live cats and dogs are not listed here, "
                                             "so this says nothing about whether a pet is available."}


def check_stock(skus: list) -> dict:
    out = {}
    for sku in skus:
        sku = str(sku).upper()
        if sku not in products():
            out[sku] = "unknown SKU"
        else:
            out[sku] = {_short(s): q for s, q in inv.stock_by_store(sku).items()}
    return {"stock": out}


HANDLERS = {"search_products": search_products, "check_stock": check_stock}


def make_handlers(record) -> dict:
    """
    Same tools, but every product the AI looks up is passed to record(sku, label)
    so the SKU is remembered in the session for later turns (tool results are
    not part of the chat history the frontend sends back).
    """
    def _search(query: str = "", category: str = ""):
        res = search_products(query, category)
        for r in res.get("results", []):
            record(r["sku"], f"{r['name']} ${r['price']:.2f}")
        return res

    def _check(skus: list):
        res = check_stock(skus)
        for sku in res["stock"]:
            if sku in products():
                p = products()[sku]
                record(sku, f"{p['name']} ${p['price']:.2f}")
        return res

    return {"search_products": _search, "check_stock": _check}

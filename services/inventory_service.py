"""
services/inventory_service.py

One place the app asks about products, prices and stock:
  - catalogue + prices come from data/json/products.json (the price source of truth)
  - stock comes from each store's own system via its adapter (services/inventory/)

Used by the AI tools (search_products / check_stock), /quote, and /order.
"""
import re
from typing import Dict, List, Optional, Tuple

from data.loader import products, stores, _load
from services.inventory import ADAPTER_TYPES, InsufficientStock
from services.inventory.file_store import LOCK
from services.pricing_service import calculate_order

_ADAPTERS = None


def adapters() -> Dict[str, object]:
    """store name -> adapter, built once from data/json/inventory_config.json."""
    global _ADAPTERS
    if _ADAPTERS is None:
        cfg = _load("inventory_config.json")
        _ADAPTERS = {
            store: ADAPTER_TYPES[c["adapter"]](store, c)
            for store, c in cfg.items()
        }
    return _ADAPTERS


def store_names() -> List[str]:
    return [s["name"] for s in stores()]


def match_store(text: str) -> Optional[str]:
    """'Happy Paws Midtown - 456 Yonge Street' / 'midtown' -> 'Happy Paws Midtown'."""
    t = (text or "").lower()
    for name in store_names():
        if name.lower() in t or name.lower().replace("happy paws ", "") in t:
            return name
    return None


# ── Stock ──────────────────────────────────────────────────────────────────────

def stock_by_store(sku: str) -> Dict[str, int]:
    return {store: a.get_level(sku) for store, a in adapters().items()}


def all_levels() -> Dict[str, Dict[str, int]]:
    return {store: a.get_levels() for store, a in adapters().items()}


def set_level(store: str, sku: str, qty: int, was: Optional[int] = None) -> bool:
    """
    Set a store's stock of one product (staff correction). `was` is the number staff saw:
    returns False, changing nothing, if orders have changed it since.
    """
    with LOCK:
        have = adapters()[store].get_level(sku)
        if was is not None and was != have:
            return False
        if qty != have:
            adapters()[store].adjust({sku: qty - have})
        return True


def reset_all() -> None:
    for a in adapters().values():
        a.reset()


# ── Catalogue lookup ───────────────────────────────────────────────────────────

def _words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in {"the", "of", "a", "and", "for"}]


def _product_view(sku: str, with_stock: bool = True) -> dict:
    p = products()[sku]
    view = {"sku": sku, "name": p["name"], "name_zh": p.get("name_zh", ""), "price": p["price"], "category": p["category"]}
    if with_stock:
        stock = stock_by_store(sku)
        view["stock_by_store"] = stock
        view["total_in_stock"] = sum(stock.values())
    return view


def search_products(query: str = "", category: str = "") -> List[dict]:
    """Rank catalogue items by how many query words appear in the name."""
    q = _words(query)
    results = []
    for sku, p in products().items():
        if category and p["category"] != category:
            continue
        name_words = set(_words(p["name"]) + _words(p["category"]))
        score = sum(1 for w in q if w in name_words or any(n.startswith(w) for n in name_words))
        if q and score == 0:
            continue
        results.append((score, sku))
    results.sort(key=lambda x: -x[0])
    if q and results:
        # keep only the best matches ('kitten food' shouldn't return every food)
        top = results[0][0]
        floor = max(1, top - (1 if len(q) >= 3 else 0))
        results = [r for r in results if r[0] >= floor]
    return [_product_view(sku) for _, sku in results[:8]]


def resolve_sku(token: str) -> Optional[str]:
    """Accept a SKU ('CAT005') or a product name; return our SKU or None."""
    t = (token or "").strip()
    if t.upper() in products():
        return t.upper()
    for sku, p in products().items():
        if t and t == p.get("name_zh"):
            return sku
    q = _words(t)
    # Customers shorten Chinese names ('皇家幼猫粮' for '皇家幼猫干粮 2kg'): accept one if a single product fits
    chars = set(re.findall(r"[\u4e00-\u9fff]", t))
    if len(chars) >= 2:
        fits = [sku for sku, p in products().items()
                if chars <= set(p.get("name_zh", "")) and set(q) <= set(_words(p.get("name_zh", "")))]
        return fits[0] if len(fits) == 1 else None
    scored = []
    for sku, p in products().items():
        name = set(_words(p["name"]))
        score = sum(1 for w in q if w in name)
        # require most of the words to match to avoid wrong guesses
        if score >= max(1 if len(q) == 1 else 2, len(q) * 0.6):
            scored.append((score, sku))
    scored.sort(reverse=True)
    if not scored or (len(scored) > 1 and scored[0][0] == scored[1][0]):
        return None  # nothing close, or ambiguous (e.g. 'Royal Canin dry food')
    return scored[0][1]


def parse_items(spec) -> Tuple[List[dict], List[str]]:
    """
    Turn an order spec into [{"sku", "qty"}].
    Accepts a list of {"sku","qty"} or the action-tag string
    'CAT005:2, CAT006:1' (names and 'x2' also tolerated).
    Returns (items, unresolved_tokens).
    """
    items, bad = {}, []
    if isinstance(spec, list):
        pairs = [(str(i.get("sku", "")), int(i.get("qty", 1) or 1)) for i in spec]
    else:
        pairs = []
        for part in re.split(r"\s*[,+]\s*", str(spec or "")):
            if not part.strip():
                continue
            m = re.match(r"^(.*?)\s*(?:[:x×]\s*(\d+))?\s*$", part.strip(), re.I)
            pairs.append((m.group(1), int(m.group(2) or 1)))
    for token, qty in pairs:
        sku = resolve_sku(token)
        if not sku or qty < 1:
            bad.append(token)
            continue
        items[sku] = items.get(sku, 0) + min(qty, 99)
    return [{"sku": s, "qty": q} for s, q in items.items()], bad


# ── Pricing (server side — never trust client prices) ──────────────────────────

def price_lines(items: List[dict]) -> List[dict]:
    lines = []
    for it in items:
        p = products()[it["sku"]]
        lines.append({
            "sku": it["sku"], "name": p["name"], "name_zh": p.get("name_zh", ""), "qty": it["qty"],
            "unit_price": p["price"], "line_total": round(p["price"] * it["qty"], 2),
        })
    return lines


def stores_that_can_fulfil(items: List[dict]) -> List[str]:
    ok = []
    for store, a in adapters().items():
        levels = a.get_levels()
        if all(levels.get(i["sku"], 0) >= i["qty"] for i in items):
            ok.append(store)
    return ok


def quote_products(items: List[dict], method: str) -> dict:
    lines    = price_lines(items)
    subtotal = round(sum(l["line_total"] for l in lines), 2)
    pricing  = calculate_order(subtotal, [], method, is_pet=False)
    return {
        "lines": lines, **pricing,
        "available_stores": stores_that_can_fulfil(items),
    }


# ── Reserve / release (called around the payment) ──────────────────────────────

def reserve(store: str, items: List[dict]) -> None:
    """Take stock out before charging. Raises InsufficientStock if not enough."""
    if not items:
        return
    adapters()[store].adjust({i["sku"]: -i["qty"] for i in items})


def release(store: str, items: List[dict]) -> None:
    """Put stock back (payment failed)."""
    if not items:
        return
    adapters()[store].adjust({i["sku"]: i["qty"] for i in items})


__all__ = [
    "InsufficientStock", "search_products", "stock_by_store", "all_levels", "reset_all",
    "parse_items", "price_lines", "quote_products", "stores_that_can_fulfil",
    "reserve", "release", "match_store", "store_names",
]

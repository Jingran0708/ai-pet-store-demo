"""
services/session_service.py

Server-side conversation state tracking.
Each customer session has a unique session_id and a structured state dict
that tracks exactly where they are in the support flow.

To swap to a real database (Redis, Postgres) later:
replace the SESSION_STORE dict with DB calls — the rest of the code doesn't change.
"""
import uuid
from datetime import datetime, timedelta
from typing import Optional

# ── In-memory store ────────────────────────────────────────────────────────────
# session_id (str) → SessionState dict
SESSION_STORE: dict = {}

# Sessions older than this are cleaned up automatically
SESSION_TTL_MINUTES = 120


# ── Stage definitions per flow ─────────────────────────────────────────────────
# Stages are ordered. Each stage has the field it's trying to collect.
FLOW_STAGES = {
    "buy-pet": [
        {"stage": "greeting",       "collects": None},
        {"stage": "pet_type",       "collects": "pet_type"},        # cat / dog
        {"stage": "experience",     "collects": "experience"},      # first-time / experienced
        {"stage": "living",         "collects": "living"},          # apartment / house
        {"stage": "family",         "collects": "family"},          # kids / other pets
        {"stage": "budget",         "collects": "budget"},          # price range
        {"stage": "lifestyle",      "collects": "lifestyle"},       # active / calm / busy
        {"stage": "recommending",   "collects": None},              # AI recommends breed
        {"stage": "kitten_shown",   "collects": "selected_kitten"}, # specific kitten chosen
        {"stage": "purchase_method","collects": "purchase_method"}, # delivery / pickup / visit
        {"stage": "checkout",       "collects": None},              # form shown
        {"stage": "completed",      "collects": None},
    ],
    "appointment": [
        {"stage": "greeting",       "collects": None},
        {"stage": "reason",         "collects": "visit_reason"},    # see pet / browse / after-sales / other
        {"stage": "booking",        "collects": None},              # form shown
        {"stage": "completed",      "collects": None},
    ],
    "products": [
        {"stage": "greeting",       "collects": None},
        {"stage": "product_inquiry","collects": "product_name"},
        {"stage": "quantity",       "collects": "quantity"},
        {"stage": "delivery_method","collects": "delivery_method"},
        {"stage": "checkout",       "collects": None},
        {"stage": "completed",      "collects": None},
    ],
    "diagnose": [
        {"stage": "greeting",       "collects": None},
        {"stage": "verify_purchase","collects": "purchased_from_us"},  # yes / no
        {"stage": "order_number",   "collects": "order_number"},
        {"stage": "verify_email",   "collects": "purchase_email"},
        {"stage": "confirm_pet",    "collects": "confirmed_pet"},
        {"stage": "purchase_age",   "collects": "days_since_purchase"},
        {"stage": "symptoms",       "collects": "symptoms"},
        {"stage": "advice_given",   "collects": None},
        {"stage": "completed",      "collects": None},
    ],
}


def _empty_state(flow: str) -> dict:
    return {
        "session_id":    "",
        "flow":          flow,
        "stage":         "greeting",
        "turn_count":    0,
        "created_at":    datetime.now().isoformat(),
        "last_active":   datetime.now().isoformat(),
        "escalated":     False,
        "escalation_count": 0,
        "collected": {
            # buy-pet
            "pet_type":        None,   # "cat" | "dog"
            "experience":      None,   # "first-time" | "experienced"
            "living":          None,   # "apartment" | "house"
            "family":          None,   # free text
            "budget":          None,   # free text e.g. "$800-1200"
            "lifestyle":       None,   # "active" | "calm" | "busy"
            "selected_breed":  None,
            "selected_kitten": None,
            "purchase_method": None,   # "delivery" | "pickup" | "visit"
            # appointment
            "visit_reason":    None,
            # products
            "product_name":    None,
            "quantity":        None,
            "delivery_method": None,
            # diagnose
            "purchased_from_us": None,
            "order_number":    None,
            "purchase_email":  None,
            "confirmed_pet":   None,
            "days_since_purchase": None,
            "symptoms":        None,
            # after-sales pet info
            "pet_name":        None,
            "pet_breed":       None,
            "pet_gender":      None,
            "pet_age":         None,
            "purchase_store":  None,
            "purchase_when":   None,
            # appointment preferences
            "preferred_store": None,
            "preferred_time":  None,
            # shared customer info (used to pre-fill forms)
            "customer_name":   None,
            "customer_email":  None,
            "customer_phone":  None,
            "address":         None,
            "city":            None,
            "postal_code":     None,
        },
        # products the AI looked up via tools: {sku: "name $price"} (most recent last)
        "seen_products": {},
        # last product order the AI opened a form for (avoid re-opening the same one)
        "last_order_signature": None,
        # safety tracking (diagnose flow)
        "safety": {
            "highest_severity":  "routine",   # "emergency"|"urgent"|"monitor"|"routine"
            "auto_escalated":    False,
            "escalation_reason": None,        # free text set at escalation time
            "events":            [],          # list of safety event dicts
            "blocked_topics":    [],          # list of blocked topic attempts
        },
    }


# ── Public API ─────────────────────────────────────────────────────────────────

def create_session(flow: str) -> dict:
    """Create a new session and return its full state."""
    session_id = str(uuid.uuid4())
    state = _empty_state(flow)
    state["session_id"] = session_id
    SESSION_STORE[session_id] = state
    _cleanup_old_sessions()
    return state


def get_session(session_id: str) -> Optional[dict]:
    """Return a session state or None if not found / expired."""
    state = SESSION_STORE.get(session_id)
    if not state:
        return None
    # Check TTL
    last = datetime.fromisoformat(state["last_active"])
    if datetime.now() - last > timedelta(minutes=SESSION_TTL_MINUTES):
        del SESSION_STORE[session_id]
        return None
    return state


def update_session(session_id: str, updates: dict) -> Optional[dict]:
    """
    Merge updates into a session. Supports dot-notation for collected fields.
    Example: update_session(sid, {"collected.pet_type": "cat", "stage": "experience"})
    """
    state = get_session(session_id)
    if not state:
        return None

    for key, value in updates.items():
        if key.startswith("collected."):
            field = key.split(".", 1)[1]
            state["collected"][field] = value
        else:
            state[key] = value

    state["last_active"] = datetime.now().isoformat()
    state["turn_count"]  = state.get("turn_count", 0) + 1
    SESSION_STORE[session_id] = state
    return state


def extract_state_from_reply(session_id: str, user_text: str, ai_reply: str,
                             facts: Optional[dict] = None) -> dict:
    """
    Store facts extracted from the conversation (see services/extract_service.py)
    and advance the stage based on action tags in the AI reply.
    Newer facts overwrite older ones, so corrections by the customer stick.
    Returns the updated state.
    """
    state = get_session(session_id)
    if not state:
        return {}

    updates = {}
    for key, value in (facts or {}).items():
        if key in state["collected"] and value not in (None, ""):
            updates[f"collected.{key}"] = value

    # ── Stage advancement based on action tags in AI reply ────────────────────
    if "[ACTION:CHECKOUT" in ai_reply:
        updates["stage"] = "checkout"
    elif "[ACTION:SHOW_APPT_FORM]" in ai_reply:
        updates["stage"] = "booking"
    elif "[ACTION:PRODUCT_ORDER" in ai_reply:
        updates["stage"] = "checkout"
    elif "[ACTION:ESCALATE]" in ai_reply or "[ACTION:CONTACT_FORM]" in ai_reply:
        updates["escalated"] = True
        updates["escalation_count"] = state.get("escalation_count", 0) + 1

    if updates:
        update_session(session_id, updates)

    return get_session(session_id)


_CONTEXT_LABELS = {
    # buy-pet
    "pet_type": "Wants to buy a", "experience": "Owner experience", "living": "Living situation",
    "family": "Family situation", "budget": "Budget", "lifestyle": "Lifestyle",
    "selected_breed": "Breed chosen", "selected_kitten": "Specific pet chosen",
    "purchase_method": "Purchase method",
    # products
    "product_name": "Product wanted", "quantity": "Quantity", "delivery_method": "Product delivery/pickup",
    # appointments
    "visit_reason": "Visit reason", "preferred_store": "Preferred store", "preferred_time": "Preferred time",
    # after-sales
    "pet_name": "Their pet's name", "pet_breed": "Their pet's breed", "pet_gender": "Their pet's gender",
    "pet_age": "Their pet's age", "purchased_from_us": "Pet bought from Happy Paws",
    "purchase_store": "Bought at store", "purchase_when": "Bought when", "symptoms": "Symptoms reported",
    "order_number": "Order number",
    # customer
    "customer_name": "Customer name", "customer_phone": "Customer phone", "customer_email": "Customer email",
    "address": "Address", "city": "City", "postal_code": "Postal code",
}

_BUY_PET_INTAKE = ["pet_type", "experience", "living", "family", "budget", "lifestyle"]


def build_state_context(session_id: str) -> str:
    """
    Build a short context string injected into the system prompt.
    Lists everything the customer has already told us so the AI never re-asks.
    """
    state = get_session(session_id)
    if not state:
        return ""

    c = state["collected"]
    lines = ["\n\n--- KNOWN FROM THIS CONVERSATION (never ask for these again) ---"]
    for key, label in _CONTEXT_LABELS.items():
        value = c.get(key)
        if value not in (None, ""):
            lines.append(f"{label}: {value}")

    seen = state.get("seen_products") or {}
    if seen:
        recent = list(seen.items())[-10:]
        lines.append("Products looked up (use these exact SKUs in PRODUCT_ORDER tags): "
                     + "; ".join(f"{sku} = {label}" for sku, label in recent))

    if state["flow"] == "buy-pet":
        missing = [k.replace("_", " ") for k in _BUY_PET_INTAKE if not c.get(k)]
        if missing:
            lines.append(f"Intake still unknown: {', '.join(missing)}")
        else:
            lines.append("All intake info collected. Proceed to recommendation if not yet done.")

    if state.get("escalated"):
        lines.append(f"Note: customer has requested human escalation {state['escalation_count']} time(s).")

    lines.append("--- END ---")
    return "\n".join(lines)


def record_seen_product(session_id: str, sku: str, label: str) -> None:
    state = get_session(session_id)
    if not state:
        return
    seen = state.setdefault("seen_products", {})
    seen.pop(sku, None)          # re-insert so the most recent stays last
    seen[sku] = label
    while len(seen) > 20:
        seen.pop(next(iter(seen)))


def get_customer_info(session_id: str) -> dict:
    """Customer details known so far, used by the frontend to pre-fill forms."""
    state = get_session(session_id)
    if not state:
        return {}
    c = state["collected"]
    reason = c.get("visit_reason")
    if not reason and c.get("selected_kitten"):
        reason = f"Visit {c['selected_kitten']}"
    if not reason and c.get("symptoms"):
        if any("\u4e00" <= ch <= "\u9fff" for ch in str(c["symptoms"])):
            reason = f"{c.get('pet_name') or '宠物'}售后健康检查：{c['symptoms']}"
        else:
            pet = c.get("pet_name") or "my pet"
            reason = f"After-sales health check for {pet}: {c['symptoms']}"
    info = {
        "name":           c.get("customer_name"),
        "phone":          c.get("customer_phone"),
        "email":          c.get("customer_email"),
        "address":        c.get("address"),
        "city":           c.get("city"),
        "postal_code":    c.get("postal_code"),
        "reason":         reason,
        "preferred_store": c.get("preferred_store"),
    }
    return {k: v for k, v in info.items() if v not in (None, "")}


def get_session_summary(session_id: str) -> dict:
    """
    Return a clean summary dict for staff handoff or analytics.
    """
    state = get_session(session_id)
    if not state:
        return {}
    c = state["collected"]
    return {
        "session_id":   session_id,
        "flow":         state["flow"],
        "stage":        state["stage"],
        "turn_count":   state["turn_count"],
        "escalated":    state["escalated"],
        "created_at":   state["created_at"],
        "customer": {
            "name":  c["customer_name"],
            "email": c["customer_email"],
            "phone": c["customer_phone"],
        },
        "intent": {
            "pet_type":        c.get("pet_type"),
            "budget":          c.get("budget"),
            "selected_breed":  c.get("selected_breed"),
            "purchase_method": c.get("purchase_method"),
            "visit_reason":    c.get("visit_reason"),
            "product_name":    c.get("product_name"),
            "order_number":    c.get("order_number"),
            "symptoms":        c.get("symptoms"),
        },
        "safety": state.get("safety", {}),
    }


def log_safety_event(session_id: str, event: dict) -> None:
    """Attach a safety event to the session and update highest severity."""
    state = get_session(session_id)
    if not state:
        return
    severity_order = ["routine", "monitor", "urgent", "emergency"]
    current  = state["safety"]["highest_severity"]
    incoming = event.get("severity", "routine")
    if severity_order.index(incoming) > severity_order.index(current):
        state["safety"]["highest_severity"] = incoming
    state["safety"]["events"].append(event)
    if event.get("auto_escalated"):
        state["safety"]["auto_escalated"] = True
    if event.get("blocked_topic") and event.get("user_text_snippet"):
        state["safety"]["blocked_topics"].append(event["user_text_snippet"])
    state["last_active"] = datetime.now().isoformat()
    SESSION_STORE[session_id] = state


def _cleanup_old_sessions():
    """Remove sessions older than SESSION_TTL_MINUTES. Called on each new session."""
    cutoff = datetime.now() - timedelta(minutes=SESSION_TTL_MINUTES)
    expired = [
        sid for sid, s in SESSION_STORE.items()
        if datetime.fromisoformat(s["last_active"]) < cutoff
    ]
    for sid in expired:
        del SESSION_STORE[sid]

"""
services/extract_service.py

Pulls structured facts out of the conversation (customer contact details,
pet info, product/quantity, intake answers) so that:
  - the AI never re-asks something the customer already said
  - checkout / appointment / contact forms can be pre-filled

Runs as a small JSON-mode OpenAI call before the main reply, so it has a short
time limit. Regex fallbacks cover email and phone.
"""
import asyncio
import json
import re
from services.ai_service import chat as ai_chat

# Fields the extractor may fill. Keys match session_service collected fields.
FIELDS = {
    # customer contact
    "customer_name":   "customer's own name (not the pet's)",
    "customer_phone":  "customer's phone number",
    "customer_email":  "customer's email address",
    "address":         "street address for delivery",
    "city":            "city",
    "postal_code":     "Canadian postal code, formatted 'A1A 1A1' (e.g. 'M5G 6H5')",
    # pet the customer already owns (after-sales)
    "pet_name":        "name of the customer's existing pet",
    "pet_breed":       "breed of the customer's existing pet",
    "pet_gender":      "'male' or 'female' for the customer's existing pet",
    "pet_age":         "age of the customer's existing pet",
    "purchased_from_us": "true/false: was their existing pet bought from Happy Paws",
    "purchase_store":  "which Happy Paws store the existing pet was bought from",
    "purchase_when":   "when the existing pet was purchased, as the customer said it",
    "symptoms":        "ALL health problems reported so far, combined (e.g. 'sneezing, runny eyes'). "
                       "Only problems — never normal behaviour like 'still eating normally'",
    # buy-a-pet intake
    "pet_type":        "'cat' or 'dog' the customer wants to buy",
    "experience":      "'first-time' or 'experienced' owner",
    "living":          "living situation, e.g. apartment/condo/house",
    "family":          "family situation, e.g. 'partner, no kids, no other pets'",
    "budget":          "budget for the pet",
    "lifestyle":       "lifestyle, e.g. active/calm/busy",
    "selected_breed":  "breed the customer chose to buy",
    "selected_kitten": "the specific kitten/puppy chosen (description and price)",
    "purchase_method": "'delivery', 'pickup' or 'visit'",
    # products
    "product_name":    "product(s) the customer wants to buy — the exact product name the assistant offered if the "
                       "customer accepted it, otherwise only the words the customer used (don't add descriptors)",
    "quantity":        "quantity of the product (number). 'a bag'/'one' = 1",
    "delivery_method": "'delivery' or 'pickup' for a product order",
    # appointments
    "visit_reason":    "short reason for an in-store visit/appointment",
    "preferred_store": "Happy Paws store the customer prefers to visit",
    "preferred_time":  "date/time the customer prefers, as they said it",
}

_PROMPT = (
    "You extract facts from a pet store customer-service chat. "
    "Read the conversation and return a JSON object containing ONLY the fields below "
    "that the CUSTOMER has clearly stated (or clearly confirmed). "
    "Do not guess, do not copy facts the assistant suggested unless the customer agreed, "
    "and OMIT any field that is unknown (never output 'unknown', 'none' or null). Use short plain values.\n\nFields:\n"
    + "\n".join(f"- {k}: {v}" for k, v in FIELDS.items())
    + "\n\nThe chat may be in Chinese. Where a field lists fixed options, always use those exact English options "
    "('cat', 'first-time', 'delivery', 'pickup', 'male', true...). Write stores as Downtown, Midtown or East End, "
    "quantity as a digit, and product_name exactly as the assistant named it. "
    "Keep names, addresses and other free text in the language the customer used."
    + "\n\nReturn JSON only, e.g. {\"customer_name\": \"Amy\", \"quantity\": 1}."
)

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")

# Chinese mobile: 11 digits starting 13-19, optional +86. Checked first, or the pattern above cuts it short.
_CN_PHONE_RE = re.compile(r"(?<!\d)(?:(?:\+|00)?86[\s-]?)?1[3-9]\d[\s-]?\d{4}[\s-]?\d{4}(?!\d)")


def _regex_facts(messages: list) -> dict:
    facts = {}
    for m in messages:
        if m.get("role") != "user":
            continue
        text = m.get("content", "")
        if e := _EMAIL_RE.search(text):
            facts["customer_email"] = e.group(0).rstrip(".-")  # drop sentence-ending dot
        if p := _CN_PHONE_RE.search(text) or _PHONE_RE.search(text):
            facts["customer_phone"] = p.group(0)
    return facts


_UNKNOWN = {"customer", "the customer", "user", "client", "unknown", "n/a", "na", "none", "null", "not provided", "not mentioned", "not specified", "-", "?"}


def _clean(value):
    if isinstance(value, str):
        value = value.strip()
        if not value or value.lower() in _UNKNOWN:
            return None
        return value
    if isinstance(value, (bool, int, float)):
        return value
    return None


async def extract_facts(messages: list) -> dict:
    """Return {field: value} for facts the customer has stated so far."""
    facts = _regex_facts(messages)
    # Only the recent part of the chat is needed; older facts are already stored.
    recent = messages[-8:]
    transcript = "\n".join(
        f"{'CUSTOMER' if m.get('role') == 'user' else 'ASSISTANT'}: "
        + re.sub(r"\[ACTION:[^\]]*\]", "", m.get("content", "")).strip()
        for m in recent
    )
    try:
        raw = await asyncio.wait_for(
            ai_chat(_PROMPT, [{"role": "user", "content": transcript}], json_mode=True, attempts=1), 8)
        data = json.loads(raw)
    except Exception as exc:  # extraction is best-effort; never break the chat
        print(f"[extract] failed: {type(exc).__name__} {exc}")
        return facts

    for key, value in data.items():
        if key in FIELDS:
            v = _clean(value)
            if v is not None and key not in facts:
                facts[key] = v
    return facts

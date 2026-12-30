"""
routers/chat.py
POST /chat

Flow:
1. Resolve or create session
2. Safety classification BEFORE calling AI. Emergencies are caught in every flow;
   the other levels apply to flow == "diagnose" only
   - emergency/urgent  → return pre-built safe response, no AI call
   - blocked topic     → return refusal, no AI call
   - monitor/routine   → inject safety disclaimer into prompt, call AI normally
3. Build enriched prompt (base + state context + safety injection)
4. Call AI
   (first: extract customer facts from the conversation into session state)
5. Update session state
6. Return reply + session metadata + known customer info (for form pre-fill)
"""
import asyncio

from fastapi import APIRouter, Depends, Request, HTTPException
from agents import REGISTRY, get_prompt
from agents.language import is_chinese, language_rules
from data.loader import cat_breeds, dog_breeds
from services.extract_service import extract_facts
from services.ai_service import chat as ai_chat, chat_with_tools
from services import agent_tools
from services import session_service as sess
from services import safety_service as safety
from services import inventory_service as inv
from services.guard import json_body, rate_limit
import re

router = APIRouter()

_PRODUCT_TAG = re.compile(r"\[ACTION:PRODUCT_ORDER\|([^|\]]+)(?:\|[^|\]]*)?\|\s*(delivery|pickup)\s*\]", re.I)


def _resolve_wanted_sku(state: dict):
    """The SKU the customer asked for, from extracted product_name (+ products the AI looked up)."""
    name = state["collected"].get("product_name")
    if not name or " and " in str(name) or "," in str(name):
        return None  # multi-product requests: trust the AI's tag
    sku = inv.resolve_sku(str(name))
    if sku:
        return sku
    # fall back to products the AI looked up this conversation
    words = set(re.findall(r"[a-z0-9]+", str(name).lower()))
    hits = [k for k, label in (state.get("seen_products") or {}).items()
            if words and words <= set(re.findall(r"[a-z0-9]+", label.lower()))]
    return hits[0] if len(hits) == 1 else None


def _guard_product_order(session_id: str, reply: str, zh: bool = False) -> str:
    """
    Make product orders reliable:
      - fix a wrong SKU in a single-item PRODUCT_ORDER tag
      - if product, quantity and delivery/pickup are all known but the AI asked
        another question instead, open the order form anyway
    """
    state = sess.get_session(session_id)
    if not state:
        return reply
    c = state["collected"]
    method = str(c.get("delivery_method") or "").lower()
    try:
        qty = int(str(c.get("quantity") or "").strip())
    except ValueError:
        qty = None
    wanted = _resolve_wanted_sku(state)

    m = _PRODUCT_TAG.search(reply)
    if m:
        items, _ = inv.parse_items(m.group(1))
        if wanted and len(items) == 1 and items[0]["sku"] != wanted:
            fixed = f"[ACTION:PRODUCT_ORDER|{wanted}:{items[0]['qty']}|{m.group(2).lower()}]"
            print(f"[guard] corrected SKU {items[0]['sku']} -> {wanted}")
            reply = reply[:m.start()] + fixed + reply[m.end():]
        sess.update_session(session_id, {"last_order_signature": f"{wanted}|{qty}|{method}"})
        return reply

    signature = f"{wanted}|{qty}|{method}"
    if wanted and qty and method in ("delivery", "pickup") and signature != state.get("last_order_signature"):
        from data.loader import products
        product = products()[wanted]
        name = product["name"]
        print(f"[guard] opening order form: {signature}")
        sess.update_session(session_id, {"last_order_signature": signature, "stage": "checkout"})
        if zh:
            how = "送货上门" if method == "delivery" else "到店自取"
            return (f"好的，{product['name_zh']} {qty} 件，{how}。订单表格已经在下方打开，里面有总价和各门店的库存情况。"
                    f" [ACTION:PRODUCT_ORDER|{wanted}:{qty}|{method}]")
        return (f"Perfect — {qty} x {name} for {method}. I've opened the order form below; it shows the "
                f"total and which stores have it in stock. [ACTION:PRODUCT_ORDER|{wanted}:{qty}|{method}]")
    return reply


_PROMISES_FORM = re.compile(r"预约表[格单]|appointment form|(?:open|opened|opening) (?:up )?the form", re.I)
_SAYS_NO_PET = re.compile(r"没有.{0,20}(?:库存|现货)|(?:缺货|售罄)|out of stock|sold out|not in stock|(?:don't|do not) have", re.I)


def _names_breed(messages: list) -> bool:
    said = " ".join(m["content"] for m in messages if m["role"] == "user").lower()
    return any(n and n.lower() in said
               for name, b in {**cat_breeds(), **dog_breeds()}.items()
               for n in (name, b.get("name_zh", ""), *b.get("aliases_zh", [])))


def _guard_appointment(session_id: str, reply: str, messages: list, zh: bool = False) -> str:
    """
    Make visit bookings reliable:
      - the AI says it is opening the form but forgets the tag: add it
      - the customer wants to visit and named a breed or a time, but the AI asks another
        question or claims the pet is out of stock (it can't know): open the form anyway
    """
    state = sess.get_session(session_id)
    if not state or "[ACTION:" in reply:
        return reply
    if _PROMISES_FORM.search(reply):
        print("[guard] added missing appointment form")
        return reply + " [ACTION:SHOW_APPT_FORM]"
    c = state["collected"]
    if (state["stage"] == "booking" or c.get("symptoms") or c.get("product_name") or not c.get("visit_reason")
            or not (c.get("preferred_time") or _names_breed(messages))):
        return reply
    if not (_SAYS_NO_PET.search(reply) or reply.rstrip().endswith(("?", "？"))):
        return reply
    print("[guard] opening appointment form")
    if zh:
        return "好的，预约表格已经在下方打开，您可以选择门店、日期和时间。具体有哪些宠物在店，门店会跟您确认。 [ACTION:SHOW_APPT_FORM]"
    return ("Happy to arrange that! I've opened the form below, where you can pick the store, date and time. "
            "The store will confirm which pets are there. [ACTION:SHOW_APPT_FORM]")


_FORM_TAG = re.compile(r"\[ACTION:(?:PRODUCT_ORDER\|[^\]]*|SHOW_APPT_FORM)\]", re.I)
_CLAIMS_DONE = re.compile(
    r"稍等|稍候|已经?(?:成功)?(?:为您|帮您|替您|给您)?(?:成功)?(?:下单|下了?订单|预约|预订|安排|完成|处理|创建|提交|记录了?您的订单)"
    r"|(?:订单|预约)已经?(?:完成|成功|确认|提交|创建|安排)"
    r"|one moment|please (?:hold|wait)"
    r"|(?:\bi've|\bi have|\bhas been|\bhave been|\bis now|\bis all) (?:\w+ )?(?:placed|completed|processed|booked|confirmed|scheduled|arranged|created)", re.I)
_SENTENCE = re.compile(r"[^。！？!?\n]*?(?:[。！？!?]+|\.(?=\s|$)|\n+|$)")


def _say_form_is_next(reply: str, zh: bool = False) -> str:
    """Opening a form is not an order or a booking yet: drop claims that it's done and say what is left to do."""
    m = _FORM_TAG.search(reply)
    if not m:
        return reply
    text = _FORM_TAG.sub("", reply)
    kept = "".join(s for s in _SENTENCE.findall(text) if not _CLAIMS_DONE.search(s))
    kept = re.sub(r"[ \t]*\n\s*", "\n\n", kept).strip()
    order = "PRODUCT_ORDER" in m.group(0).upper()
    if zh:
        last = "请在下方表格填好信息并付款，付款后订单才算完成。" if order else "请在下方表格选好日期和时间并提交，提交后才算预约成功。"
    else:
        last = ("Please fill in the form below and pay to complete your order." if order
                else "Please pick a date and time in the form below and submit it to confirm your visit.")
    return f"{kept}{'' if zh or not kept else ' '}{last} {m.group(0)}"


# Longest the customer waits for the AI (the page itself gives up after 60 seconds)
REPLY_TIMEOUT = 40
MAX_MESSAGES = 40


def _clean_messages(raw) -> list:
    """Keep only plain customer/assistant text, so nobody can send their own system instructions."""
    out = []
    for m in (raw if isinstance(raw, list) else [])[-MAX_MESSAGES:]:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
            out.append({"role": m["role"], "content": m["content"][:2000 if m["role"] == "user" else 4000]})
    return out


@router.post("/chat", dependencies=[Depends(rate_limit("chat", 20, 60, total_per_hour=600))])
async def chat(request: Request):
    body       = await json_body(request)
    messages   = _clean_messages(body.get("messages"))
    if not messages or messages[-1]["role"] != "user":
        raise HTTPException(status_code=400, detail="Please type a message.")
    flow       = str(body.get("flow"))
    flow       = flow if flow in REGISTRY else "buy-pet"
    session_id = str(body.get("session_id") or "")
    user_text  = messages[-1]["content"] if messages else ""
    zh         = is_chinese(body.get("lang", "en"), user_text)

    # ── 1. Resolve or create session ───────────────────────────────────────────
    state = sess.get_session(session_id) if session_id else None
    if not state:
        state      = sess.create_session(flow)
        session_id = state["session_id"]

    # ── 2. Safety check ────────────────────────────────────────────────────────
    safety_injection = ""
    pre_built_reply  = None

    classification = safety.classify(user_text)
    if flow == "diagnose" or classification["severity"] == "emergency":
        severity       = classification["severity"]
        matched        = classification["matched_keywords"]

        # Log the safety event to the session
        event = safety.build_safety_event(
            session_id  = session_id,
            user_text   = user_text,
            classification = classification,
            response_type  = "pending",
        )

        if classification["blocked_topic"] and severity != "emergency":
            # Refuse immediately — no AI call
            pre_built_reply = safety.build_blocked_topic_response()
            event["response_type"] = "blocked"
            sess.log_safety_event(session_id, event)

        elif severity == "emergency":
            # Bypass AI entirely — return emergency response
            pre_built_reply = safety.build_emergency_response(zh)
            event["response_type"] = "pre_built"
            sess.log_safety_event(session_id, event)
            sess.update_session(session_id, {
                "escalated": True,
                "escalation_count": state.get("escalation_count", 0) + 1,
            })

        elif severity == "urgent":
            # Bypass AI — return urgent response
            pre_built_reply = safety.build_urgent_response(matched)
            event["response_type"] = "pre_built"
            sess.log_safety_event(session_id, event)
            sess.update_session(session_id, {
                "escalated": True,
                "escalation_count": state.get("escalation_count", 0) + 1,
            })

        else:
            # monitor or routine — let AI answer but inject safety constraints
            safety_injection = safety.build_safety_prompt_injection(severity, matched)
            event["response_type"] = "ai_with_disclaimer"
            sess.log_safety_event(session_id, event)

    # ── 3. If pre-built reply exists, skip AI call ─────────────────────────────
    if pre_built_reply:
        # Still update session state from the exchange
        facts = await extract_facts(messages)
        sess.extract_state_from_reply(session_id, user_text, pre_built_reply, facts)
        current = sess.get_session(session_id)
        return {
            "choices":      [{"message": {"content": pre_built_reply}}],
            "session_id":   session_id,
            "customer":     sess.get_customer_info(session_id),
            "stage":        current["stage"] if current else "unknown",
            "safety_level": classification["severity"],
            "auto_escalated": True,
        }

    # ── 4. Extract facts first, so the reply already knows what was just said ──
    #    (e.g. "2 bags of X delivered" -> don't ask quantity / delivery again)
    facts = await extract_facts(messages)
    sess.extract_state_from_reply(session_id, user_text, "", facts)

    base_prompt   = get_prompt(flow)
    state_context = sess.build_state_context(session_id)
    full_prompt   = base_prompt + state_context + safety_injection + (language_rules() if zh else "")

    try:
        if flow == "buy-pet":
            reply = await asyncio.wait_for(ai_chat(full_prompt, messages), REPLY_TIMEOUT)
        else:
            # general agent can look up live products, prices and per-store stock
            handlers = agent_tools.make_handlers(
                lambda sku, label: sess.record_seen_product(session_id, sku, label))
            reply = await asyncio.wait_for(
                chat_with_tools(full_prompt, messages, agent_tools.TOOLS, handlers), REPLY_TIMEOUT)
            reply = _guard_product_order(session_id, reply, zh)
            reply = _guard_appointment(session_id, reply, messages, zh)
            reply = _say_form_is_next(reply, zh)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    except asyncio.TimeoutError:
        print("[ai] reply timed out")
        raise HTTPException(status_code=504, detail="The assistant took too long to reply.")

    # ── 5. Update session state (stage changes from action tags) ──────────────
    sess.extract_state_from_reply(session_id, user_text, reply)
    current = sess.get_session(session_id)

    return {
        "choices":      [{"message": {"content": reply}}],
        "session_id":   session_id,
        "customer":     sess.get_customer_info(session_id),
        "stage":        current["stage"] if current else "unknown",
        "safety_level": (
            classification["severity"]
            if flow == "diagnose" and user_text
            else None
        ),
        "auto_escalated": False,
    }

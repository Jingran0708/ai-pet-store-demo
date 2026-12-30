"""
routers/phone.py
Handles incoming Twilio phone calls and runs the AI Phone Agent conversation.

ARCHITECTURE (v3 — structured state):
We keep the FULL conversation history per call (not a summary) and ask the AI
to return JSON each turn: {"reply": ..., "state": {...}, "ready_to_book": bool}.
The AI maintains its own state because it actually understands the conversation —
we just persist whatever it returns. No regex guessing of name/breed/store/etc.

Twilio webhook flow:
1. POST /voice/incoming   <- Twilio calls this when someone dials the number
2. We reply with TwiML: <Say> (AI's reply) + <Gather> (listen for next turn)
3. POST /voice/respond    <- Twilio posts back what the caller said (speech or DTMF)
4. We append to history, call the AI, parse its JSON, persist state
5. When ready_to_book is true and required fields are present, we book it,
   text the customer, and email the store — then close the call.
"""
from html import escape

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from twilio.request_validator import RequestValidator
import asyncio
import json
import re

from agents.phone_agent import build_prompt
from services.ai_service import chat as ai_chat
from services import appointment_service as appt_svc
from services import call_store
from services import order_service
from services.email_service import send as send_email, STORE_EMAIL
from services.sms_service import TWILIO_AUTH_TOKEN, send_appointment_confirmation_sms
from config import STORES

router = APIRouter()

# Twilio drops the call if we take more than 15 seconds to answer, so the AI gets less than that
AI_SECONDS = 9


async def _from_twilio(request: Request) -> None:
    """Reject webhooks that Twilio did not sign, so strangers can't run up the AI and SMS bill."""
    if not TWILIO_AUTH_TOKEN:
        return      # phone line not set up (local development)
    form = await request.form()
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    url = str(request.url.replace(scheme=proto))
    if not RequestValidator(TWILIO_AUTH_TOKEN).validate(url, dict(form), request.headers.get("x-twilio-signature", "")):
        print("[phone] rejected a request without a valid Twilio signature")
        raise HTTPException(status_code=403, detail="Forbidden")


REQUIRED_FOR_BOOKING = ["name", "store", "date", "time", "phone"]


def _new_call() -> dict:
    return {
        "history": [],
        "state": {
            "name": None, "pet_name": None, "intent": None, "breed": None,
            "store": None, "date": None, "time": None, "reason": None, "phone": None,
        },
        "bookings": [],         # visits booked in this call, see _visit()
        "last_prompt": "",
        "noinput_count": 0,
        "ai_failures": 0,       # in a row
        "awaiting_callback_number": False,
    }


def _twiml(say_text: str, call: dict = None, gather: bool = True, hangup: bool = False, allow_keypad: bool = False) -> Response:
    """Build a TwiML response. gather=True listens for the next turn."""
    safe_text = say_text.replace("&", "and").replace("<", "").replace(">", "")
    if gather and call is not None:
        call["last_prompt"] = safe_text
    if gather:
        if allow_keypad:
            extra = " You can also type it on your keypad, followed by the pound key."
            input_attr = "speech dtmf"
            finish_key_attr = ' finishOnKey="#"'
        else:
            extra = ""
            input_attr = "speech"
            finish_key_attr = ""
        body = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Gather input="{input_attr}" action="/voice/respond" method="POST" speechTimeout="3" timeout="8"
            actionOnEmptyResult="true"{finish_key_attr} language="en-US">
        <Say voice="Polly.Joanna-Neural">{safe_text}{extra}</Say>
    </Gather>
    <Redirect method="POST">/voice/respond</Redirect>
</Response>"""
    else:
        body = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say voice="Polly.Joanna-Neural">{safe_text}</Say>
    {"<Hangup/>" if hangup else ""}
</Response>"""
    return Response(content=body, media_type="application/xml")


@router.post("/voice/incoming", dependencies=[Depends(_from_twilio)])
async def voice_incoming(request: Request, tasks: BackgroundTasks):
    """First webhook Twilio hits when a call comes in."""
    form = await request.form()
    call_sid = form.get("CallSid", "")

    call = _new_call()
    call_store.remember(call_sid, call)

    greeting = "Hi there, thanks for calling Happy Paws Pets! Can I start with your name?"
    call["history"].append({"role": "assistant", "content": greeting})
    response = _twiml(greeting, call=call)
    tasks.add_task(call_store.save, call_sid, json.dumps(call))
    tasks.add_task(call_store.forget_old)
    return response


@router.post("/voice/respond", dependencies=[Depends(_from_twilio)])
async def voice_respond(request: Request, tasks: BackgroundTasks):
    """Called every time Twilio finishes transcribing (or keying in) what the caller said."""
    form = await request.form()
    call_sid = form.get("CallSid", "")

    call = call_store.recall(call_sid) or await run_in_threadpool(call_store.load, call_sid) or _new_call()
    call_store.remember(call_sid, call)

    response = await _next_turn(call_sid, call, form, tasks)
    # Runs after Twilio has its answer, so the caller doesn't wait for it
    tasks.add_task(call_store.save, call_sid, json.dumps(call))
    return response


async def _next_turn(call_sid: str, call: dict, form, tasks: BackgroundTasks) -> Response:
    """Work out what to say next."""
    caller_number = form.get("From", "")
    user_text = form.get("SpeechResult", "")
    digits = form.get("Digits", "")

    # Keypad entry counts as input too — most often used for a phone number.
    if digits and not user_text:
        user_text = digits

    if not user_text:
        call["noinput_count"] += 1
        if call["noinput_count"] >= 3:
            return _twiml(
                "I'm having trouble hearing you, so I'll let you go for now — please feel free to call back. Goodbye!",
                gather=False, hangup=True,
            )
        name = call["state"].get("name")
        prefix = f"Sorry {name}, I didn't catch that clearly — " if name else "Sorry, I didn't catch that clearly — "
        last_q = call["last_prompt"] or "could you tell me how I can help you today?"
        return _twiml(f"{prefix}{last_q}", call=call)

    call["noinput_count"] = 0
    call["history"].append({"role": "user", "content": user_text})

    if _wants_live_agent(user_text) and not call.get("awaiting_callback_number"):
        name = call["state"].get("name")
        name_part = f" {name}," if name else ","
        reply = (
            f"I'm sorry{name_part} our store agent is currently not available to speak on the phone. "
            "I'm trained to help you and your furry friend, so if you need to ask something about buying a pet, "
            "booking an appointment, or anything else, you can talk to me. If you still need to speak with an "
            "agent, you can leave your contact number and our store agent will get back to you shortly."
        )
        call["history"].append({"role": "assistant", "content": reply})
        call["awaiting_callback_number"] = True
        return _twiml(reply, call=call, allow_keypad=True)

    if call.get("awaiting_callback_number"):
        phone_match = re.search(r"(\+?1?[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}", user_text)
        call["awaiting_callback_number"] = False
        if phone_match or digits:
            number_to_leave = phone_match.group(0) if phone_match else digits
            store_html = f"""
            <h2>Customer Requested a Callback</h2>
            <p><strong>Name:</strong> {escape(str(call['state'].get('name') or 'Unknown'))}</p>
            <p><strong>Callback number:</strong> {escape(number_to_leave)}</p>
            """
            await run_in_threadpool(order_service.save_inquiry, call["state"].get("name") or "Unknown caller",
                                    number_to_leave, "", "Asked for a call back.", "phone")
            tasks.add_task(send_email, STORE_EMAIL, "Customer Callback Request", store_html)
            reply = "Thank you, I've passed your number along and our team will reach out to you shortly. Is there anything else I can help you with in the meantime?"
        else:
            reply = "No problem — feel free to call back anytime if you'd like to leave a number. Is there anything else I can help you with?"
        call["history"].append({"role": "assistant", "content": reply})
        return _twiml(reply, call=call)

    today_str = appt_svc.store_now().strftime("%A, %B %d, %Y")
    base_prompt = build_prompt(today=today_str)
    context_note = _build_context_note(call["state"], caller_number, call["bookings"])
    full_prompt = base_prompt + context_note

    raw_reply, parsed = await _ask_ai(full_prompt, call["history"])
    if raw_reply is None:
        call["ai_failures"] = call.get("ai_failures", 0) + 1
        if call["ai_failures"] >= 2:
            return _twiml(
                "I'm having trouble connecting right now. Please call back in a moment, or visit our website. Goodbye!",
                gather=False, hangup=True,
            )
        reply = "Sorry, I had a little trouble there. Could you say that one more time?"
        call["history"].append({"role": "assistant", "content": reply})
        return _twiml(reply, call=call, allow_keypad=bool(digits))
    call["ai_failures"] = 0

    if parsed is None:
        # Still not JSON after a retry — fall back to plain text so the call doesn't break,
        # but state/ready_to_book are NOT trusted this turn.
        print(f"[phone] {call_sid} AI reply was not valid JSON")
        spoken_reply = _strip_json_artifacts(raw_reply)
        ready_to_book = False
    else:
        spoken_reply = str(parsed.get("reply") or "").strip() or "Sorry, could you say that again?"
        new_state = parsed.get("state")
        if not isinstance(new_state, dict):
            new_state = {}
        # Merge: keep any previously known field if the AI returned null/missing for it.
        for key in call["state"]:
            incoming = new_state.get(key)
            if incoming:
                call["state"][key] = str(incoming)
        ready_to_book = parsed.get("ready_to_book") is True

    call["history"].append({"role": "assistant", "content": spoken_reply})

    # The AI may keep saying "ready" after a booking, so only a different visit counts as a new one
    visit = _visit(call["state"])
    if visit in call["bookings"] or (call["bookings"] and not any(visit[1:])):
        ready_to_book = False

    is_closing = "goodbye" in spoken_reply.lower() and not ready_to_book

    if ready_to_book:
        missing = [f for f in REQUIRED_FOR_BOOKING if not call["state"].get(f)]
        if missing:
            print(f"[phone] {call_sid} not ready to book, missing: {missing}")
            # The AI's own line may say it is booked, so ask for what's missing instead
            nudge = f"I just need your {missing[0]} to finish booking. Could you give me that?"
            call["history"][-1]["content"] = nudge
            return _twiml(nudge, call=call, allow_keypad=missing[0] == "phone")
        booked, confirmation_line = await run_in_threadpool(_do_booking, call, caller_number, tasks)
        if not booked:
            # The AI's own line says it is booked, so leave it out; the caller can pick another time
            call["state"]["time"] = None
            call["history"][-1]["content"] = confirmation_line
            return _twiml(confirmation_line, call=call)
        call["bookings"].append(visit)
        # A second visit needs its own date, time and reason
        call["state"].update(date=None, time=None, reason=None)
        final_text = f"{spoken_reply} {confirmation_line}"
        call["history"].append({"role": "assistant", "content": confirmation_line})
        return _twiml(final_text, call=call, gather=True)  # keep listening in case they have more requests

    if is_closing:
        return _twiml(spoken_reply, call=call, gather=False, hangup=True)

    return _twiml(spoken_reply, call=call, allow_keypad=_wants_phone(spoken_reply))


def _visit(state: dict) -> list:
    """What makes two bookings the same visit. A list, so it survives being saved as JSON."""
    return [state.get("store"), state.get("date"), state.get("time")]


async def _ask_ai(prompt: str, history: list) -> tuple:
    """Returns (raw reply, parsed reply). (None, None) if the AI didn't answer in time."""
    raw = None

    async def ask():
        nonlocal raw
        raw = await ai_chat(prompt, history, json_mode=True)
        parsed = _parse_ai_json(raw)
        if parsed is None:
            # Should be rare now that json_mode is enforced server-side, but keep one retry as a safety net.
            parsed = _parse_ai_json(await ai_chat(prompt + (
                "\n\nYOUR PREVIOUS RESPONSE WAS REJECTED because it was not valid JSON. "
                f"Your previous response was: {raw!r}. "
                "Take the same meaning/content as that response, but output it as ONLY the required JSON object "
                "format described above. No exceptions."
            ), history, json_mode=True))
        return parsed

    try:
        parsed = await asyncio.wait_for(ask(), AI_SECONDS)
        return raw, parsed
    except (RuntimeError, asyncio.TimeoutError) as exc:
        print(f"[phone] AI did not answer: {type(exc).__name__}")
        return raw, None


def _wants_phone(spoken_reply: str) -> bool:
    """True if this turn's reply is asking about a phone number, so we should allow keypad entry too."""
    lower = spoken_reply.lower()
    return any(k in lower for k in ["calling from", "phone number", "different number", "text the confirmation"])


def _wants_live_agent(user_text: str) -> bool:
    """True if the caller is explicitly asking to speak with a human/live agent/real person."""
    lower = user_text.lower()
    phrases = [
        "speak with a live agent", "speak with an agent", "speak with a real person",
        "talk to a live agent", "talk to an agent", "talk to a real person",
        "talk with an agent", "talk with a real person", "talk with a live agent",
        "speak to a human", "talk to a human", "real person", "human agent",
        "speak with someone", "talk to someone else", "customer service representative",
    ]
    return any(p in lower for p in phrases)


def _build_context_note(state: dict, caller_number: str, bookings: list) -> str:
    """Tells the AI the current known state and caller's number, as ground truth to carry forward."""
    lines = ["\n\nCURRENT STATE (carry every non-null field forward unchanged unless corrected):"]
    lines.append(json.dumps(state))
    if caller_number:
        lines.append(f"\ncaller_number (the number they're calling from): {caller_number}")
    if bookings:
        lines.append(
            f"\nNOTE: already booked in this call [store, date, time]: {json.dumps(bookings)}. If the caller wants "
            "something else now, help them, and only set ready_to_book true again if they want an ADDITIONAL "
            "appointment and have confirmed its date, time and reason. You cannot change or cancel a booking: "
            "for that, ask them to call the store directly, and keep ready_to_book false."
        )
    lines.append(
        "\n\nREMINDER — YOUR ENTIRE RESPONSE MUST BE ONE JSON OBJECT, NOTHING ELSE. "
        'Format: {"reply": "...", "state": {"name": ..., "pet_name": ..., "intent": ..., "breed": ..., '
        '"store": ..., "date": ..., "time": ..., "reason": ..., "phone": ...}, "ready_to_book": true/false}. '
        "Do not write plain conversational text outside the JSON. Do not use markdown code fences."
    )
    return "\n".join(lines)


def _parse_ai_json(raw: str):
    """Extract and parse the JSON object the AI was instructed to return. Returns None if invalid."""
    parsed = _load_json(raw)
    return parsed if isinstance(parsed, dict) else None


def _load_json(raw: str):
    text = raw.strip()
    # Strip markdown code fences if the model added them despite instructions.
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        # Try to find the first {...} block as a fallback.
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except (json.JSONDecodeError, ValueError):
                return None
        return None


def _strip_json_artifacts(raw: str) -> str:
    """If JSON parsing failed entirely, at least remove obvious JSON punctuation so speech doesn't sound broken."""
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    if text.startswith("{"):
        # Best-effort: try to pull out a "reply" value even if the rest is malformed.
        match = re.search(r'"reply"\s*:\s*"(.*?)"\s*[,}]', text, re.DOTALL)
        if match:
            return match.group(1)
        return "Sorry, could you say that again?"
    return text


def _do_booking(call: dict, caller_number: str, tasks: BackgroundTasks) -> tuple:
    """Book the appointment. The text and email go out afterwards. Returns (booked, line to say)."""
    s = call["state"]
    name = s.get("name") or "Guest"
    pet_name = s.get("pet_name") or ""
    store = s.get("store") or (STORES[0]["name"] if STORES else "Happy Paws")
    date = s.get("date")
    time = s.get("time")
    phone = s.get("phone") or caller_number or ""
    base_reason = s.get("reason") or "General visit"
    reason = f"{base_reason} (Pet: {pet_name})" if pet_name else base_reason

    if not appt_svc.is_valid_slot(store, date, time):
        print(f"[phone] not a bookable slot: {store!r} {date!r} {time!r}")
        return False, "I'm sorry, I can't book that time. Visits start every half hour, from 11 AM to 7:30 PM. What other time works for you?"

    if not appt_svc.has_enough_notice(date, time):
        print(f"[phone] not enough notice: {date!r} {time!r}")
        return False, "That time is a bit too soon for us to prepare — appointments need at least two hours notice. What later time works for you?"

    try:
        appt_id = appt_svc.book(store, date, time, {
            "name": name, "phone": phone, "email": "", "reason": reason,
        }, "phone")
    except Exception as exc:        # its text can contain customer details
        print(f"[phone] booking could not be saved: {type(exc).__name__}")
        return False, "I'm sorry, I couldn't save that booking just now. What time would you like me to try again for?"
    if not appt_id:
        print(f"[phone] slot taken: {store!r} {date!r} {time!r}")
        return False, "It looks like that time slot is already taken. What other time works for you?"
    store_phone = appt_svc.get_store_phone(store)
    print(f"[phone] booked {appt_id}")

    store_html = f"""
    <h2>New Phone Appointment Booking</h2>
    <p><strong>Confirmation #:</strong> {appt_id}</p>
    <p><strong>Customer:</strong> {escape(str(name))}</p>
    <p><strong>Pet:</strong> {escape(str(pet_name or 'N/A'))}</p>
    <p><strong>Phone:</strong> {escape(str(phone))}</p>
    <p><strong>Store:</strong> {escape(str(store))} ({store_phone})</p>
    <p><strong>Date:</strong> {escape(str(date))}</p>
    <p><strong>Time:</strong> {escape(str(time))}</p>
    <p><strong>Reason:</strong> {escape(str(reason))}</p>
    """
    tasks.add_task(_notify, appt_id, store_html, dict(
        name=name, appt_id=appt_id, store=store, date=date, time=time, to_number=phone))

    is_medical_concern = s.get("intent") == "aftersale" and _sounds_medical(reason)
    if is_medical_concern:
        confirmation = (
            f"Your appointment for your furry friend has been confirmed, and a text message will be sent "
            f"shortly. If there's an emergency with your pet before then, please reach out to a vet right away."
        )
    else:
        confirmation = (
            f"Great news, your appointment is booked! Your confirmation number is {appt_id}, "
            f"and a text message will be sent shortly."
        )

    return True, f"{confirmation} Is there anything else I can help you with?"


def _notify(appt_id: str, store_html: str, sms: dict) -> None:
    """Text the customer and email the store. One failing doesn't stop the other."""
    print(f"[phone] {appt_id} text: {send_appointment_confirmation_sms(**sms)}")
    print(f"[phone] {appt_id} email: {send_email(STORE_EMAIL, f'Phone Booking Confirmed - {appt_id}', store_html)}")


def _sounds_medical(reason: str) -> bool:
    """Heuristic check for whether a reason describes a pet health/behaviour concern (for tone purposes only)."""
    if not reason:
        return False
    keywords = [
        "sick", "ill", "vomit", "diarrhea", "not eating", "won't eat", "lethargic", "limping",
        "injury", "injured", "pain", "fever", "bleeding", "behaviour", "behavior", "anxious",
        "aggressive", "won't stop", "throwing up", "infection", "wound", "swelling", "allergic",
    ]
    lower = reason.lower()
    return any(k in lower for k in keywords)

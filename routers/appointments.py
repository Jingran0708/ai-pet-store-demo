"""
routers/appointments.py
GET  /slots       — times that can be booked at a store on a date
POST /appointment — book a slot, email the customer and notify the store
"""
from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from services import appointment_service as appt_svc
from services.email_service import send_appointment_confirmation
from services.guard import field, json_body, rate_limit, valid_email

router = APIRouter()


@router.get("/slots")
def slots(store: str = "", date: str = ""):
    return {"slots": appt_svc.open_slots(store[:200], date[:20])}


@router.post("/appointment", dependencies=[Depends(rate_limit("appointment", 8, 600))])
async def book_appointment(request: Request):
    body = await json_body(request)
    name, phone, email, store, date, time = (
        field(body, k) for k in ("name", "phone", "email", "store", "date", "time"))
    reason = field(body, "reason", 500)

    if not (name and phone and valid_email(email)):
        return {"success": False, "error": "Please enter your name, phone number and a valid email."}
    if not appt_svc.is_valid_slot(store, date, time):
        return {"success": False, "error": "Please choose a store, date and time from the list."}
    if not appt_svc.has_enough_notice(date, time):
        return {"success": False, "error": "Appointments must be booked at least 2 hours in advance. Please walk in or choose a later time."}

    appt_id = await run_in_threadpool(
        appt_svc.book, store, date, time, {"name": name, "phone": phone, "email": email, "reason": reason})
    if not appt_id:
        return {"success": False, "error": "That time slot is already taken. Please choose a different time."}

    # Sending email is slow: run it in a thread so other visitors aren't held up
    email_status = await run_in_threadpool(
        send_appointment_confirmation,
        name=name, email=email, phone=phone,
        appt_id=appt_id, store=store.split(" - ")[0].strip(), store_phone=appt_svc.get_store_phone(store),
        date=date, time=time, reason=reason,
    )
    return {"success": True, "appt_id": appt_id, "email_status": email_status}

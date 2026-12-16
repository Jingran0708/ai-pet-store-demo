"""
routers/contact.py
POST /contact — human escalation / inquiry submission.
"""
from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from services.email_service import send_inquiry_notification
from services.guard import field, json_body, rate_limit, valid_email

router = APIRouter()


@router.post("/contact", dependencies=[Depends(rate_limit("contact", 5, 600))])
async def contact_agent(request: Request):
    body = await json_body(request)
    name, email, phone = (field(body, k) for k in ("name", "email", "phone"))
    inquiry = field(body, "inquiry", 2000)
    if not name or not (phone or email) or (email and not valid_email(email)):
        return {"success": False, "error": "Please enter your name and a valid phone number or email."}

    status = await run_in_threadpool(send_inquiry_notification, name, email, phone, inquiry)
    # The inquiry only exists in the store's email, so don't claim success if that failed
    if status in ("failed", "store_failed"):
        return {"success": False, "error": "We couldn't send your message. Please try again or call us."}
    return {"success": True, "email_status": status}

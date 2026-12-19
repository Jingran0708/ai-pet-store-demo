"""
routers/contact.py
POST /contact — human escalation / inquiry submission.
"""
from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from services.email_service import send_inquiry_notification
from services import order_service
from services.guard import field, json_body, rate_limit, valid_email

router = APIRouter()


@router.post("/contact", dependencies=[Depends(rate_limit("contact", 5, 600))])
async def contact_agent(request: Request):
    body = await json_body(request)
    name, email, phone = (field(body, k) for k in ("name", "email", "phone"))
    inquiry = field(body, "inquiry", 2000)
    if not name or not (phone or email) or (email and not valid_email(email)):
        return {"success": False, "error": "Please enter your name and a valid phone number or email."}

    # Saved for the dashboard first, so nothing is lost if the email fails
    await run_in_threadpool(order_service.save_inquiry, name, phone, email, inquiry, "web")
    status = await run_in_threadpool(send_inquiry_notification, name, email, phone, inquiry)
    return {"success": True, "email_status": status}

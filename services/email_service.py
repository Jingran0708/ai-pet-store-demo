"""
services/email_service.py
All email sending logic lives here.
Now using Resend API instead of Gmail SMTP.
"""
import os
import urllib.request
import urllib.error
import json
import ssl
import certifi
from html import escape
import time
from collections import deque
from config import EMAIL_FROM, EMAIL_MAX_PER_ADDRESS_HOUR, EMAIL_MAX_PER_DAY, STORE_EMAIL

# Use certifi's CA bundle so HTTPS works on macOS python.org builds too
_SSL_CTX = ssl.create_default_context(cafile=certifi.where())

RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()

BRAND_PURPLE = "#534AB7"
BRAND_LIGHT  = "#EEEDFE"
BRAND_BG     = "#f7f6f2"


def _base_layout(header_title: str, header_sub: str, body_html: str) -> str:
    return f"""
    <div style="font-family:sans-serif;max-width:560px;margin:0 auto;color:#1a1a1a">
      <div style="background:{BRAND_PURPLE};padding:24px 32px;border-radius:12px 12px 0 0">
        <h1 style="color:white;margin:0;font-size:22px">Happy Paws Pet Store</h1>
        <p style="color:{BRAND_LIGHT};margin:6px 0 0">{header_sub}</p>
      </div>
      <div style="background:{BRAND_BG};padding:32px;border-radius:0 0 12px 12px">
        {body_html}
        <p style="font-size:14px">With love,<br><strong>The Happy Paws Team</strong></p>
        <p style="font-size:12px;color:#6b6b6b;margin-top:20px">Happy Paws is a fictional store used in a product demo. You got this email because someone entered this address there.</p>
      </div>
    </div>"""


_recent: deque = deque()   # (time, address) of customer emails in the last day


def _within_limits(address: str) -> bool:
    """Count this customer email, or return False if a cap is reached."""
    now = time.time()
    while _recent and now - _recent[0][0] > 86400:
        _recent.popleft()
    address = address.strip().lower()
    last_hour = sum(1 for t, a in _recent if a == address and now - t < 3600)
    if len(_recent) >= EMAIL_MAX_PER_DAY or last_hour >= EMAIL_MAX_PER_ADDRESS_HOUR:
        return False
    _recent.append((now, address))
    return True


def _send_one(recipient: str, subject: str, html_body: str) -> str:
    """Send one email via Resend. Returns '' on success, or an error message."""
    payload = json.dumps({
        "from": EMAIL_FROM,
        "to": [recipient],
        "subject": subject,
        "html": html_body,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
            # Cloudflare in front of Resend blocks urllib's default UA (error 1010)
            "User-Agent": "HappyPaws/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, context=_SSL_CTX, timeout=15) as resp:
            resp.read()
        return ""
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code} - {e.read().decode()}"
    except Exception as exc:
        return str(exc)


def send(to_addr: str, subject: str, html_body: str) -> str:
    """
    Send an HTML email to the customer and the store, independently:
    one failing does not stop the other.
    Returns 'sent', 'customer_failed', 'store_failed' or 'failed'.
    Error details go to the server log only: this status is shown to website visitors.
    """
    if to_addr and to_addr != STORE_EMAIL and not _within_limits(to_addr):
        print("[email] limit reached, nothing sent")
        return "failed"
    recipients = [r for r in dict.fromkeys([to_addr, STORE_EMAIL]) if r]
    if not recipients:
        return "failed"

    failed = []
    for recipient in recipients:
        err = _send_one(recipient, subject, html_body)
        if err:
            label = "store" if recipient == STORE_EMAIL else "customer"
            print(f"[email] send to {label} failed: {err}")
            failed.append(label)

    if not failed:
        return "sent"
    if len(failed) < len(recipients):
        return f"{failed[0]}_failed"
    return "failed"


def send_appointment_confirmation(
    name: str, email: str, phone: str,
    appt_id: str, store: str, store_phone: str,
    date: str, time: str, reason: str,
) -> str:
    # Escape visitor input so nobody can inject links or HTML into our emails
    name, phone, store, date, time, reason = (escape(str(v)) for v in (name, phone, store, date, time, reason))
    body = f"""
    <p>Hi <strong>{name}</strong>, your appointment is confirmed!</p>
    <div style="background:white;border-radius:10px;padding:20px;margin:20px 0;border:1px solid #e0dff8">
      <table style="width:100%;font-size:14px">
        <tr><td style="color:#6b6b6b;padding:4px 0">Appointment ID</td><td style="text-align:right"><strong>{appt_id}</strong></td></tr>
        <tr><td style="color:#6b6b6b;padding:4px 0">Store</td><td style="text-align:right">{store}</td></tr>
        <tr><td style="color:#6b6b6b;padding:4px 0">Store Phone</td><td style="text-align:right">{store_phone}</td></tr>
        <tr><td style="color:#6b6b6b;padding:4px 0">Date</td><td style="text-align:right">{date}</td></tr>
        <tr><td style="color:#6b6b6b;padding:4px 0">Time</td><td style="text-align:right">{time}</td></tr>
        <tr><td style="color:#6b6b6b;padding:4px 0">Reason</td><td style="text-align:right">{reason}</td></tr>
        <tr><td style="color:#6b6b6b;padding:4px 0">Your Phone</td><td style="text-align:right">{phone}</td></tr>
      </table>
    </div>
    <p style="font-size:14px;color:#6b6b6b">Please arrive 5 minutes early. To reschedule, contact us at least 2 hours before your appointment.</p>"""
    html = _base_layout("Appointment", "Appointment Confirmation", body)
    return send(email, f"Appointment Confirmed - {appt_id}", html)


def send_order_confirmation(
    name: str, email: str, order_id: str,
    item: str, item_price: float, addons: list,
    tax: float, delivery_fee: float, total: float,
    card_last4: str, method: str,
    address: str = "", pickup_store: str = "", pickup_time: str = "",
    delivery_time: str = "", delivery_from_store: str = "", store_phone: str = "",
    is_pet: bool = False, simulated_payment: bool = False,
) -> str:
    name, item, address, pickup_store, pickup_time, delivery_time = (
        escape(str(v)) for v in (name, item, address, pickup_store, pickup_time, delivery_time))
    addons_rows = "".join(
        f"<tr><td style='color:#6b6b6b;padding:4px 0'>{a.get('name','')}</td>"
        f"<td style='text-align:right'>${a.get('price','')}</td></tr>"
        for a in addons
    )
    delivery_fee_str = "FREE" if delivery_fee == 0 else f"${delivery_fee:.2f}"

    if method == "pickup":
        delivery_row = (
            f"<tr><td style='color:#6b6b6b;padding:4px 0'>Pickup Store</td><td style='text-align:right'>{pickup_store}</td></tr>"
            f"<tr><td style='color:#6b6b6b;padding:4px 0'>Pickup Time</td><td style='text-align:right'>{pickup_time}</td></tr>"
        )
    else:
        delivery_row = f"<tr><td style='color:#6b6b6b;padding:4px 0'>Delivery Address</td><td style='text-align:right'>{address}</td></tr>"
        if delivery_time:
            delivery_row += f"<tr><td style='color:#6b6b6b;padding:4px 0'>Delivery Time</td><td style='text-align:right'>{delivery_time}</td></tr>"

    pet_note = ""
    if is_pet and method == "delivery":
        pet_note = (
            f"<div style='background:#e8f4fd;border-radius:8px;padding:12px;margin:16px 0;font-size:13px;color:#1a6fa8'>"
            f"<strong>Delivery Info:</strong> Your pet will be delivered from our <strong>{delivery_from_store}</strong> branch. "
            f"Our delivery staff will call you when they are on the way. "
            f"For questions, contact the store at <strong>{store_phone}</strong>.</div>"
        )

    payment_note = (
        "<p style='background:#fff3cd;color:#856404;border-radius:8px;padding:12px;font-size:13px'>"
        "This is a demo order. The payment was simulated and no money was charged.</p>"
        if simulated_payment else "")

    body = f"""
    <p>Hi <strong>{name}</strong>, thank you for your order!</p>
    {payment_note}
    {pet_note}
    <div style="background:white;border-radius:10px;padding:20px;margin:20px 0;border:1px solid #e0dff8">
      <table style="width:100%;font-size:14px">
        <tr><td style="color:#6b6b6b;padding:4px 0">Order ID</td><td style="text-align:right"><strong>{order_id}</strong></td></tr>
        <tr><td style="color:#6b6b6b;padding:4px 0">{item}</td><td style="text-align:right">${item_price:.2f}</td></tr>
        {addons_rows}
        <tr><td style="color:#6b6b6b;padding:4px 0">Tax (HST 13%)</td><td style="text-align:right">${tax:.2f}</td></tr>
        <tr><td style="color:#6b6b6b;padding:4px 0">Delivery Fee</td><td style="text-align:right">{delivery_fee_str}</td></tr>
        <tr style="border-top:1px solid #e0dff8"><td style="padding:8px 0;font-weight:700">Total</td><td style="text-align:right;font-weight:700;font-size:16px">${total:.2f}</td></tr>
        <tr><td style="color:#6b6b6b;padding:4px 0">Card</td><td style="text-align:right">**** **** **** {card_last4}</td></tr>
        {delivery_row}
      </table>
    </div>
    <p style="font-size:14px;color:#6b6b6b">Thank you for shopping with Happy Paws!</p>"""
    html = _base_layout("Order", "Order Confirmation", body)
    return send(email, f"Order Confirmed - {order_id}", html)


def send_inquiry_notification(name: str, email: str, phone: str, inquiry: str) -> str:
    to_addr = email
    name, email, phone, inquiry = (escape(str(v)) for v in (name, email, phone, inquiry))
    body = f"""
    <h2 style="color:{BRAND_PURPLE}">New Customer Inquiry</h2>
    <table style="font-size:14px;width:100%">
      <tr><td style="color:#6b6b6b;padding:6px 0;width:120px">Name</td><td>{name}</td></tr>
      <tr><td style="color:#6b6b6b;padding:6b 0">Email</td><td>{email}</td></tr>
      <tr><td style="color:#6b6b6b;padding:6px 0">Phone</td><td>{phone}</td></tr>
      <tr><td style="color:#6b6b6b;padding:6px 0;vertical-align:top">Inquiry</td><td>{inquiry}</td></tr>
    </table>"""
    return send(to_addr, "We received your inquiry - Happy Paws", body)

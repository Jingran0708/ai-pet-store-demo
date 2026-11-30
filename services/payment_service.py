"""
services/payment_service.py
Charge a card via Square's CreatePayment API using a token from Square Web Payments SDK.
"""
import uuid
import httpx
from config import SQUARE_ACCESS_TOKEN, SQUARE_LOCATION_ID, SQUARE_BASE_URL

SQUARE_VERSION = "2025-01-23"

# Customer-friendly messages for common Square decline codes
_FRIENDLY_ERRORS = {
    "GENERIC_DECLINE":          "Your card was declined. Please try a different card.",
    "CVV_FAILURE":              "The security code (CVV) is incorrect. Please check and try again.",
    "ADDRESS_VERIFICATION_FAILURE": "The postal code doesn't match your card. Please check and try again.",
    "INVALID_EXPIRATION":       "The card expiry date is invalid. Please check and try again.",
    "INVALID_CARD":             "This card number is invalid. Please check and try again.",
    "CARD_EXPIRED":             "This card has expired. Please use a different card.",
    "INSUFFICIENT_FUNDS":       "Insufficient funds. Please try a different card.",
    "CARD_NOT_SUPPORTED":       "This card type is not supported. Please try a different card.",
    "TRANSACTION_LIMIT":        "This card's transaction limit was exceeded. Please try a different card.",
}


async def create_payment(source_id: str, amount: float, note: str = "", buyer_email: str = "") -> dict:
    """
    Returns {"success": True, "payment_id", "card_last4", "receipt_url"}
         or {"success": False, "error"}.
    """
    cents = int(round(amount * 100))
    if cents <= 0:
        return {"success": False, "error": "Invalid order amount."}

    payload = {
        "source_id": source_id,
        "idempotency_key": str(uuid.uuid4()),
        "amount_money": {"amount": cents, "currency": "CAD"},
        "location_id": SQUARE_LOCATION_ID,
        "note": note[:500],
    }
    if buyer_email:
        payload["buyer_email_address"] = buyer_email

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            res = await client.post(
                f"{SQUARE_BASE_URL}/v2/payments",
                json=payload,
                headers={
                    "Authorization": f"Bearer {SQUARE_ACCESS_TOKEN}",
                    "Square-Version": SQUARE_VERSION,
                    "Content-Type": "application/json",
                },
            )
        data = res.json()
    except Exception as e:
        print(f"[square] request failed: {e}")
        return {"success": False, "error": "Payment service unavailable. Please try again."}

    if res.status_code >= 400 or "errors" in data:
        errs = data.get("errors") or [{}]
        print(f"[square] payment error: {errs}")
        code = errs[0].get("code", "")
        if code in _FRIENDLY_ERRORS:
            msg = _FRIENDLY_ERRORS[code]
        elif errs[0].get("category") == "PAYMENT_METHOD_ERROR":
            msg = "Your card could not be charged. Please check your details or try a different card."
        else:
            msg = "Payment could not be processed. Please try again later."
        return {"success": False, "error": msg}

    payment = data.get("payment", {})
    card = payment.get("card_details", {}).get("card", {})
    return {
        "success":     True,
        "payment_id":  payment.get("id", ""),
        "card_last4":  card.get("last_4", "****"),
        "receipt_url": payment.get("receipt_url", ""),
    }

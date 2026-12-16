"""
config.py - single source of truth for env vars and business constants.
Store locations and policies now live in data/json/ - not here.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# Product brand, shown as "Powered by ..." in the chat widget
BRAND_NAME:         str   = "WagReply"

# API keys
OPENAI_API_KEY:     str   = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL:       str   = "gpt-4o-mini"
OPENAI_MAX_TOKENS:  int   = 600
OPENAI_TEMPERATURE: float = 0.7

# Voice (OpenAI text-to-speech, used by the web chat)
TTS_MODEL:           str = "gpt-4o-mini-tts"
TTS_VOICE:           str = "coral"
TTS_INSTRUCTIONS:    str = "Speak like a warm, friendly pet store assistant: natural, lively and caring, at a brisk conversational pace without long pauses."
TTS_MAX_CHARS:       int = 600   # the web page sends at most 500
TTS_MAX_PER_SESSION: int = 60    # spending guards: over the cap, the browser voice is used
TTS_MAX_PER_HOUR:    int = 300

# Email (sent via Resend; RESEND_API_KEY is read in services/email_service.py)
STORE_EMAIL:        str = os.getenv("STORE_EMAIL", "").strip()
# Sender address. Resend's default test address only delivers to the Resend account
# owner; to email anyone else, verify a domain in Resend and set EMAIL_FROM, e.g.
#   Happy Paws Pet Store <hello@yourdomain.com>
EMAIL_FROM:         str = os.getenv("EMAIL_FROM", "").strip() or "Happy Paws Pet Store <onboarding@resend.dev>"
# Visitors can type any address, so cap emails to stop the demo being used to spam people
EMAIL_MAX_PER_ADDRESS_HOUR: int = 5
EMAIL_MAX_PER_DAY:          int = 45   # each also sends a store copy; Resend's free plan allows 100 a day

# Square payments (sandbox or production)
SQUARE_ACCESS_TOKEN:   str = os.getenv("SQUARE_ACCESS_TOKEN", "").strip()
SQUARE_APPLICATION_ID: str = os.getenv("SQUARE_APPLICATION_ID", "").strip()
SQUARE_LOCATION_ID:    str = os.getenv("SQUARE_LOCATION_ID", "").strip()
SQUARE_ENVIRONMENT:    str = os.getenv("SQUARE_ENVIRONMENT", "sandbox").strip().lower()
SQUARE_BASE_URL:       str = (
    "https://connect.squareup.com" if SQUARE_ENVIRONMENT == "production"
    else "https://connect.squareupsandbox.com"
)
SQUARE_ENABLED:        bool = bool(SQUARE_ACCESS_TOKEN and SQUARE_APPLICATION_ID and SQUARE_LOCATION_ID)

# Business constants (source of truth is now data/json/policies.json)
# These are kept here as Python-accessible fallbacks used by services.
from data.loader import get_appointment_policy as _ap, get_delivery_policy as _dp

_appt   = _ap()
_prod   = _dp("product")
_pet    = _dp("pet")

APPOINTMENT_ADVANCE_HOURS:        int   = _appt.get("advance_hours", 2)
SLOT_DURATION_MINUTES:            int   = _appt.get("slot_minutes", 30)
STORE_OPEN_HOUR:                  int   = _appt.get("open_hour", 11)
STORE_CLOSE_HOUR:                 int   = _appt.get("close_hour", 20)

HST_RATE:                         float = 0.13
PRODUCT_FREE_DELIVERY_THRESHOLD:  float = float(_prod.get("free_threshold", 60.0))
PRODUCT_DELIVERY_FEE:             float = float(_prod.get("standard_fee", 9.99))
PET_DELIVERY_FEE_GTA:             float = float(_pet.get("gta_fee", 50.0))

# STORES is now loaded from data/json/stores.json via data.loader.stores()
# Import it here so existing code that does `from config import STORES` still works
from data.loader import stores as _stores
STORES = _stores()

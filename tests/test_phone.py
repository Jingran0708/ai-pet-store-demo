"""
Phone booking tests. Nothing real is called: no .env, AI, texts, emails or live database.

Run with:  python -m unittest discover tests
"""
import asyncio
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.update(
    PYTHON_DOTENV_DISABLED="1", OPENAI_API_KEY="fake", RESEND_API_KEY="", STORE_EMAIL="",
    TWILIO_ACCOUNT_SID="", TWILIO_AUTH_TOKEN="", TWILIO_PHONE_NUMBER="",
    DATABASE_URL=f"sqlite:///{Path(_TMP.name).as_posix()}/test.db",
)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from twilio.base.exceptions import TwilioRestException

from main import app
from routers import phone
from services import call_store, sms_service
from services.appointment_service import store_now
from services.db import appointments, engine, phone_calls

DAY = (store_now() + timedelta(days=3)).strftime("%Y-%m-%d")
CALLER = "+14165550199"
BOOKING = {"name": "Sam", "store": "Happy Paws Midtown", "date": DAY, "time": "3:00 PM",
           "reason": "see a puppy", "phone": CALLER}


def ai(reply="Okay.", ready=False, **state):
    return json.dumps({"reply": reply, "state": state, "ready_to_book": ready})


class PhoneTest(unittest.TestCase):
    def setUp(self):
        call_store._calls.clear()
        with engine.begin() as db:
            db.execute(delete(appointments))
            db.execute(delete(phone_calls))
        self.answers, self.prompts, self.texts, self.emails = [], [], [], []

        async def fake_ai(prompt, history, json_mode=False):
            self.prompts.append((prompt, json.dumps(history)))
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            if answer == "hang":
                await asyncio.sleep(30)
            return answer

        def fake_sms(**kw):
            self.texts.append(kw)
            return "sent"

        def fake_email(*args):
            self.emails.append(args)
            return "sent"

        for name, fake in (("ai_chat", fake_ai), ("send_appointment_confirmation_sms", fake_sms),
                           ("send_email", fake_email)):
            p = patch.object(phone, name, fake)
            p.start()
            self.addCleanup(p.stop)
        self.log = io.StringIO()
        redirect = contextlib.redirect_stdout(self.log)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)
        self.http = TestClient(app)
        self.http.post("/voice/incoming", data={"CallSid": "CA1"})

    def say(self, text, *answers):
        self.answers = list(answers)
        r = self.http.post("/voice/respond", data={"CallSid": "CA1", "From": CALLER, "SpeechResult": text})
        self.assertEqual(r.status_code, 200)
        return r.text

    def booked(self):
        with engine.connect() as db:
            return [tuple(r) for r in db.execute(
                select(appointments.c.store, appointments.c.starts_at).order_by(appointments.c.starts_at))]

    def test_books_and_notifies_once(self):
        said = self.say("yes", ai("Lovely.", True, **BOOKING))
        self.assertIn("confirmation number is APT", said)
        self.assertEqual(self.booked(), [("Happy Paws Midtown", f"{DAY} 15:00")])
        self.assertEqual((len(self.texts), len(self.emails)), (1, 1))
        self.assertEqual(self.texts[0]["to_number"], CALLER)

    def test_second_visit_in_same_call_is_booked(self):
        self.say("yes", ai(ready=True, **BOOKING))
        said = self.say("another at four", ai(ready=True, **{**BOOKING, "time": "4:00 PM"}))
        self.assertIn("confirmation number is APT", said)
        self.assertEqual([b[1] for b in self.booked()], [f"{DAY} 15:00", f"{DAY} 16:00"])
        self.assertEqual(len(self.texts), 2)

    def test_repeated_ready_does_not_book_again(self):
        self.say("yes", ai(ready=True, **BOOKING))
        said = self.say("thanks", ai("You're welcome!", True, **BOOKING))
        self.assertIn("You're welcome!", said)
        self.assertNotIn("taken", said)
        self.assertEqual((len(self.booked()), len(self.texts)), (1, 1))

    def test_goodbye_after_booking_hangs_up(self):
        for leftover in ({}, BOOKING):
            with self.subTest(leftover=leftover):
                self.setUp()
                self.say("yes", ai(ready=True, **BOOKING))
                self.assertIn("<Hangup/>", self.say("no thanks", ai("Goodbye!", True, **leftover)))

    def test_taken_slot_can_be_retried(self):
        self.say("yes", ai(ready=True, **BOOKING))
        self.http.post("/voice/incoming", data={"CallSid": "CA1"})
        said = self.say("yes", ai("You're all booked!", True, **BOOKING))
        self.assertIn("already taken", said)
        self.assertNotIn("all booked", said)
        self.assertIn("APT", self.say("four then", ai(ready=True, **{**BOOKING, "time": "4:00 PM"})))
        self.assertEqual(len(self.booked()), 2)

    def test_missing_detail_is_asked_for_without_claiming_success(self):
        said = self.say("yes", ai("You're all booked!", True, **{**BOOKING, "phone": None}))
        self.assertIn("need your phone", said)
        self.assertNotIn("all booked", said)
        self.assertIn("dtmf", said)
        self.assertEqual(self.booked(), [])

    def test_database_failure_keeps_the_call_going(self):
        with patch.object(phone.appt_svc, "book", side_effect=RuntimeError(CALLER)):
            said = self.say("yes", ai("You're all booked!", True, **BOOKING))
        self.assertIn("couldn't save", said)
        self.assertIn("<Gather", said)
        self.assertEqual(self.texts, [])

    def test_slow_ai_answers_in_time_then_recovers(self):
        with patch.object(phone, "AI_SECONDS", 0.2):
            said = self.say("hello", "hang")
        self.assertIn("one more time", said)
        self.assertIn("<Gather", said)
        self.assertIn("Hi Sam", self.say("I'm Sam", ai("Hi Sam", name="Sam")))

    def test_two_ai_failures_in_a_row_end_the_call(self):
        self.assertNotIn("<Hangup/>", self.say("hello", RuntimeError()))
        self.assertIn("<Hangup/>", self.say("hello", RuntimeError()))

    def test_time_limit_is_below_twilios(self):
        self.assertLessEqual(phone.AI_SECONDS, 10)

    def test_odd_ai_replies_do_not_drop_the_call(self):
        for odd in ('{"reply": null, "state": null}', '{"reply": 5, "state": []}', '{"state": {"phone": 4165550199}}'):
            self.assertIn("<Gather", self.say("hello", odd))
        self.assertIn("<Gather", self.say("hello", "[]", "[]"))
        self.assertIn("Fixed", self.say("hello", "not json", ai("Fixed")))

    def test_call_continues_after_a_restart(self):
        self.say("I'm Sam", ai(name="Sam"))
        self.say("yes", ai(ready=True, **BOOKING))
        call_store._calls.clear()
        self.say("thanks", ai("Bye", True, **BOOKING))
        prompt, history = self.prompts[-1]
        self.assertIn('"name": "Sam"', prompt)
        self.assertIn("already booked in this call", prompt)
        self.assertIn("I'm Sam", history)
        self.assertEqual(len(self.booked()), 1)

    def test_old_calls_are_deleted(self):
        call_store.save("OLD", "{}")
        call_store.remember("OLD", {})
        with patch.object(call_store, "KEEP_SECONDS", -5):
            call_store.forget_old()
        self.assertIsNone(call_store.recall("OLD"))
        self.assertIsNone(call_store.load("OLD"))

    def test_logs_have_no_customer_details(self):
        self.say("I'm Sam", ai("Hi Sam", True, **{**BOOKING, "date": None}))
        self.say("yes", ai(ready=True, **BOOKING))
        log = self.log.getvalue()
        self.assertIn("booked APT", log)
        for private in ("Sam", CALLER, "puppy"):
            self.assertNotIn(private, log)

    def test_sms_error_hides_the_number(self):
        with patch.multiple(sms_service, TWILIO_ACCOUNT_SID="x", TWILIO_AUTH_TOKEN="x", TWILIO_PHONE_NUMBER="x"), \
                patch.object(sms_service, "Client", side_effect=TwilioRestException(400, "/", f"bad {CALLER}", 21211)):
            self.assertEqual(sms_service.send_sms(CALLER, "hi"), "failed: Twilio error 21211")

    def test_unsigned_requests_are_rejected(self):
        with patch.object(phone, "TWILIO_AUTH_TOKEN", "secret"):
            self.assertEqual(self.http.post("/voice/incoming", data={"CallSid": "X"}).status_code, 403)


if __name__ == "__main__":
    unittest.main()

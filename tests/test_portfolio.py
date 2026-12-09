import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from db import connection, get_appointment, latest_active_appointment


class AppointmentDemo(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = create_app({
            "TESTING": True, "DATABASE": str(Path(temp.name) / "appointments.db"),
            "META_APP_SECRET": "fixture-only", "META_VERIFY_TOKEN": "fixture-check",
            "GOOGLE_TOKEN_FILE": str(Path(temp.name) / "unused.json"),
        })
        self.client = self.app.test_client()
        outbound = patch("whatsapp.send_payload", return_value={})
        self.sent = outbound.start()
        self.addCleanup(outbound.stop)

    def message(self, text):
        payload = {"entry": [{"changes": [{"value": {"messages": [{
            "from": "demo-sender", "type": "text", "text": {"body": text}
        }]}}]}]}
        body = json.dumps(payload).encode()
        digest = hmac.new(b"fixture-only", body, hashlib.sha256).hexdigest()
        response = self.client.post("/webhook", data=body, content_type="application/json",
                                    headers={"X-Hub-Signature-256": "sha256=" + digest})
        self.assertEqual(response.status_code, 200)

    def test_booking_lifecycle(self):
        for value in ("BOOK_APPOINTMENT", "NEW_PATIENT", "Demo Patient", "demo@example.org",
                      "HYDRAFACIAL", "20/12/2099", "4:30 PM", "CONFIRM_BOOKING"):
            self.message(value)
        with self.app.app_context():
            booked = latest_active_appointment("demo-sender")
            self.assertEqual(booked["status"], "Confirmed")
            key = booked["appointment_id"]
        self.message("MANAGE_APPOINTMENT")
        self.message("MANAGE_VIEW")
        self.assertIn(key, self.sent.call_args.args[0]["interactive"]["body"]["text"])
        for value in ("MANAGE_APPOINTMENT", "MANAGE_RESCHEDULE", "21/12/2099", "5:30 PM"):
            self.message(value)
        with self.app.app_context():
            appt = get_appointment(key)
            self.assertEqual((appt["status"], appt["preferred_date"], appt["preferred_time"]),
                             ("Rescheduled", "21/12/2099", "5:30 PM"))
        self.message("MANAGE_APPOINTMENT")
        self.message("MANAGE_CANCEL")
        with self.app.app_context():
            self.assertIsNone(latest_active_appointment("demo-sender"))
            self.assertEqual(get_appointment(key)["status"], "Cancelled")

    def test_urgent_request_saved_offline(self):
        self.message("URGENT_APPOINTMENT")
        self.message("Fictional test request")
        with self.app.app_context():
            self.assertEqual(connection().execute("SELECT COUNT(*) FROM urgent_requests").fetchone()[0], 1)
        self.assertIn("unconfirmed", self.sent.call_args.args[0]["interactive"]["body"]["text"])

    def test_closed_webhook_and_oauth_defaults(self):
        self.assertEqual(self.client.get("/health").json["ok"], True)
        self.assertEqual(self.client.post("/webhook", json={}).status_code, 401)
        self.app.config["META_APP_SECRET"] = ""
        self.assertEqual(self.client.post("/webhook", json={}).status_code, 401)
        self.assertEqual(self.client.get("/google/callback").status_code, 403)
        with patch.dict("os.environ", {"SKINFIX_ADMIN_PASSWORD": ""}):
            self.assertEqual(self.client.get("/google/connect").status_code, 503)

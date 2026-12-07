import hashlib
import hmac
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402

CONFIG = {
    "flow_url": "https://example.com/api/v1/prediction/abc",
    "flow_key": "",
    "voice": "cartesia",
    "speed": "normal",
    "greeting": "",
    "public_base_url": "",
}


def sign(secret, t, body):
    return hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()


class PayloadTests(unittest.TestCase):
    def test_minimal_payload_has_flow_url_only(self):
        payload = server.build_session_payload(CONFIG, {})
        self.assertEqual(payload["apexflow"], {"url": CONFIG["flow_url"]})
        self.assertNotIn("callback_url", payload)

    def test_adds_flow_key_callback_and_session(self):
        cfg = {**CONFIG, "flow_key": "k", "public_base_url": "https://x.ngrok.app"}
        payload = server.build_session_payload(cfg, {"session_id": "user-1", "speed": "fast"})
        self.assertEqual(payload["apexflow"]["api_key"], "k")
        self.assertEqual(payload["callback_url"], "https://x.ngrok.app/webhook")
        self.assertEqual((payload["session_id"], payload["speed"]), ("user-1", "fast"))

    def test_rejects_bad_session_id_and_speed(self):
        with self.assertRaises(ValueError):
            server.build_session_payload(CONFIG, {"session_id": "bad id!"})
        with self.assertRaises(ValueError):
            server.build_session_payload(CONFIG, {"speed": "warp"})


class SignatureTests(unittest.TestCase):
    body = b'{"type":"reply"}'

    def test_accepts_valid_signature(self):
        header = f"t=1000,v1={sign('s3cret', 1000, self.body)}"
        self.assertTrue(server.verify_signature("s3cret", header, self.body, now=1010))

    def test_rejects_wrong_secret_tampered_body_and_old_timestamp(self):
        header = f"t=1000,v1={sign('s3cret', 1000, self.body)}"
        self.assertFalse(server.verify_signature("other", header, self.body, now=1010))
        self.assertFalse(server.verify_signature("s3cret", header, b"{}", now=1010))
        self.assertFalse(server.verify_signature("s3cret", header, self.body, now=2000))

    def test_rejects_missing_secret_or_header(self):
        self.assertFalse(server.verify_signature("", "t=1,v1=x", self.body))
        self.assertFalse(server.verify_signature("s", "", self.body))
        self.assertFalse(server.verify_signature("s", "garbage", self.body))


if __name__ == "__main__":
    unittest.main()

import hashlib
import hmac
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.server import sign_webhook  # noqa: E402

SIG_RE = re.compile(r"^t=(\d+),v1=([0-9a-f]{64})$")


class WebhookSignatureTests(unittest.TestCase):
    def test_format(self):
        body = b'{"action":"ping"}'
        sig = sign_webhook(body, "test-secret", ts=1700000000)
        m = SIG_RE.fullmatch(sig)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), "1700000000")
        self.assertEqual(len(m.group(2)), 64)

    def test_digest_is_hmac_of_timestamp_dot_raw_body(self):
        key = "test-secret"
        body = b'{"action":"ping"}'
        ts = 1700000000
        sig = sign_webhook(body, key, ts=ts)
        expected = hmac.new(
            key.encode("utf-8"),
            f"{ts}.".encode("utf-8") + body,
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(sig, f"t={ts},v1={expected}")

    def test_signs_exact_json_bytes(self):
        key = "test-secret"
        payload = {"action": "clear", "item_id": "abc"}
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        other = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ts = 1700000001
        sig = sign_webhook(body, key, ts=ts)
        # A compact encoding of the same object must not produce the same digest.
        if body != other:
            compact = sign_webhook(other, key, ts=ts)
            self.assertNotEqual(sig, compact)
        # Recompute against the exact bytes that would go on the wire.
        expected = hmac.new(
            key.encode("utf-8"),
            f"{ts}.".encode("utf-8") + body,
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(sig.split("v1=", 1)[1], expected)

    def test_default_timestamp_is_unix_seconds(self):
        body = b'{"action":"ping"}'
        sig = sign_webhook(body, "test-secret")
        m = SIG_RE.fullmatch(sig)
        self.assertIsNotNone(m)
        self.assertGreater(int(m.group(1)), 1_700_000_000)


if __name__ == "__main__":
    unittest.main()

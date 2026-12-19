import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

MODULE_PATH = Path(__file__).parents[1] / "scripts" / "preflight_capabilities.py"
spec = importlib.util.spec_from_file_location("preflight_capabilities", MODULE_PATH)
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)


class PreflightTests(unittest.TestCase):
    def test_png_is_400_square_and_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "a.png"
            second = Path(tmp) / "b.png"
            encoded = preflight.make_quadrant_png(first)
            preflight.make_quadrant_png(second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(first.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(first.read_bytes()[16:24], (400).to_bytes(4, "big") * 2)
            self.assertGreater(len(encoded), 1000)

    def test_semantic_gate_requires_all_labels(self):
        self.assertTrue(preflight.semantic_pass("Q1 Q2 Q3 Q4"))
        self.assertTrue(preflight.semantic_pass("q1, q2; q3 and q4"))
        self.assertFalse(preflight.semantic_pass("Q1 Q2 Q3"))

    def test_secret_and_private_address_redaction(self):
        secret = "sk-" + "test-value-that-is-long"
        private_ip = "192.168." + "1.2"
        clean = preflight.safe_excerpt("token=" + secret + " ip=" + private_ip, [secret])
        self.assertNotIn(secret, clean)
        self.assertNotIn(private_ip, clean)
        self.assertIn("[redacted]", clean)
        self.assertIn("[private-address]", clean)

    def test_openai_response_extraction(self):
        payload = {"choices": [{"message": {"content": "Q1 Q2 Q3 Q4"}}]}
        self.assertTrue(preflight.semantic_pass(preflight.response_text(payload, "openai")))

    def test_markdown_has_no_credentials(self):
        data = {"generated_at": "now", "remote": {}, "providers": {"p": {"tests": {"m": {"http_status": 200, "semantic_pass": True}}}}}
        text = preflight.markdown_report(data)
        self.assertIn("| p | `m` | 200 | True | PASS |", text)
        self.assertNotIn("access_token", text)

    def test_placeholder_credential_is_resolved_from_environment(self):
        env = {"HERMES_PROVIDER_EXAMPLE_API_KEY": "resolved-value"}
        self.assertEqual(preflight.resolve_secret("${HERMES_PROVIDER_EXAMPLE_API_KEY}", env), "resolved-value")
        self.assertEqual(preflight.resolve_secret("literal-token", env), "literal-token")
        self.assertEqual(preflight.resolve_secret("${MISSING_VARIABLE}", env), "")

    def test_served_model_id_falls_back_when_listing_is_unavailable(self):
        # A read-only lookup against an unreachable endpoint must not raise and
        # must fall back to the configured identifier.
        fallback = "/opt/models/example/model.gguf"
        resolved = preflight.served_model_id("http://127.0.0.1:9/v1", "token", 1.0, ["token"], fallback)
        self.assertEqual(resolved, fallback)


if __name__ == "__main__":
    unittest.main()

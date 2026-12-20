import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import zoa
from zoa_usage import BudgetStop, Meter, tokens


class UsageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.meter = Meter(self.folder, "gemini", "test")

    def test_rates_and_no_private_content(self):
        self.meter.configure(1, 4, 1)
        self.meter.record(
            {
                "usage": {
                    "total_input_tokens": 500,
                    "total_output_tokens": 8,
                    "total_thought_tokens": 2,
                },
                "text": "private payload",
            },
            "ok",
        )
        self.assertAlmostEqual(self.meter.spent, 0.00054)
        self.assertNotIn(b"private payload", self.meter.path.read_bytes())
        self.assertEqual(Meter(self.folder, "gemini", "test").rates, (1, 4, 1))
        self.assertIsNone(Meter(self.folder, "openai", "test").rates)
        self.assertEqual(self.meter.history()[0][3:6], (1, 500, 10))

    def test_budget_and_missing_usage(self):
        self.meter.configure(10, 100, 0.1)
        with self.assertRaises(BudgetStop):
            self.meter.check("small")
        self.meter.configure(10, 100, 1)
        self.meter.check("small")
        self.meter.record({}, "error")
        with self.assertRaises(BudgetStop):
            self.meter.check("small")
        self.assertEqual(self.meter.history()[0][-2:], (None, 1))
        for bad in [-1, float("nan"), float("inf")]:
            with self.assertRaises(ValueError):
                self.meter.configure(bad, 1, 1)

    @patch("urllib.request.urlopen")
    def test_clients(self, send):
        for fn, args, fields, answer in [
            (
                zoa.call_claude_api,
                [],
                ("input_tokens", "output_tokens"),
                {"content": [{"type": "text", "text": "ok"}]},
            ),
            (
                zoa.call_openai_compatible_api,
                ["https://example.test"],
                ("prompt_tokens", "completion_tokens"),
                {"choices": [{"message": {"content": "ok"}}]},
            ),
            (
                zoa.call_gemini_api,
                [],
                ("total_input_tokens", "total_output_tokens"),
                {"outputs": [{"text": "ok"}]},
            ),
        ]:
            msg = MagicMock()
            msg.__enter__.return_value.read.return_value = json.dumps(
                {**answer, "usage": dict(zip(fields, (10, 12)))}
            ).encode()
            send.return_value = msg
            data = {}
            self.assertEqual(fn(*args, "k", "model", "test", usage=data), "ok")
            self.assertEqual(tokens(data), (10, 12))

    def test_rejected_retry_and_nullable_thinking(self):
        self.meter.configure(1, 2, 1)
        self.meter.record({}, "rejected")
        self.meter.check("retry")
        self.assertEqual(self.meter.missing, 0)
        self.assertEqual(
            tokens(
                {
                    "usage": {
                        "total_input_tokens": 20,
                        "total_output_tokens": 100,
                        "total_thought_tokens": None,
                    }
                }
            ),
            (20, 100),
        )
        self.assertEqual(
            zoa.resolve_model_name("  ", "OpenAI")[0], zoa.PROVIDER_DEFAULT_MODELS["OpenAI"]
        )

    @patch("urllib.request.urlopen")
    def test_request_limits(self, send):
        send.return_value.__enter__.return_value.read.return_value = b"{}"
        for fn, args, field in [
            (zoa.call_claude_api, [], "max_tokens"),
            (zoa.call_gemini_api, [], "max_output_tokens"),
            (
                zoa.call_openai_compatible_api,
                ["https://api.openai.com/v1/chat/completions"],
                "max_completion_tokens",
            ),
            (
                zoa.call_openai_compatible_api,
                ["https://api.deepseek.com/v1/chat/completions"],
                "max_tokens",
            ),
        ]:
            with self.assertRaises(ValueError):
                fn(*args, "key", "model", "test")
            data = json.loads(send.call_args.args[0].data)
            self.assertEqual(data.get("generation_config", data)[field], 4000)

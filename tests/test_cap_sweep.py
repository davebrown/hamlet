import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from hamlet import cap_sweep
from hamlet.acceptance import digest, freeze_bytes, freeze_json
from hamlet.providers import ProviderError


LONG = "word " * 2000  # about 10,000 characters


def raw(body):
    return f"From: a@example.invalid\r\nSubject: s\r\n\r\n{body}".encode()


class CapSweepTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.result = {
            "predicted": "spam", "input_tokens": 100, "output_tokens": 9,
            "cached_input_tokens": 0, "reasoning_tokens": 0, "uncached_input_tokens": 100,
            "cache_write_input_tokens": 0, "cache_write_short_tokens": 0,
            "cache_write_long_tokens": 0, "estimated_cost_usd": .0002, "usage_complete": True,
            "returned_model": "gpt-6.2-sol", "stop_reason": "completed"}

    def items(self):
        rows = [{"account": "a", "sha256": f"{i:064x}", "effective_sha256": f"{i:064x}",
                 "cohort": "random:x", "body": body}
                for i, body in enumerate(("short", LONG, LONG, LONG))]
        labels = {rows[0]["sha256"]: "spam", rows[1]["sha256"]: "ham",
                  rows[2]["sha256"]: "unsure", rows[3]["sha256"]: "spam"}
        return cap_sweep.build_items(rows, labels, lambda row: raw(row["body"]))

    def plan_dir(self):
        items = self.items()
        data = "".join(json.dumps(i, sort_keys=True) + "\n" for i in items).encode()
        plan = {"kind": cap_sweep.VERSION, "caps": list(cap_sweep.CAPS), "system": "classify",
                "inputs_sha256": hashlib.sha256(data).hexdigest(), "messages": len(items)}
        directory = self.root / "runs" / f"cap-sweep-{digest(plan)}"
        freeze_bytes(directory / "inputs.jsonl", data)
        freeze_json(directory / "plan.json", plan)
        return directory

    def test_keeps_only_changed_inputs_with_definite_labels(self):
        items = self.items()
        self.assertEqual([i["expected"] for i in items], ["ham", "spam"])
        for item in items:
            self.assertLess(len(item["inputs"]["4000"]), len(item["inputs"]["16000"]))

    def test_schedule_rotates_cap_order(self):
        plan, items = cap_sweep.load(self.plan_dir())
        requests = cap_sweep.schedule(plan, items)
        self.assertEqual([r["arm"] for r in requests],
                         ["4000", "16000", "32000", "16000", "32000", "4000"])

    def test_runs_all_caps_resumes_and_reports_changes(self):
        directory = self.plan_dir()
        with patch.object(cap_sweep.providers, "classify", return_value=self.result) as classify:
            report = cap_sweep.evaluate(directory, self.root, "gpt-6.2-sol",
                                        environment={}, max_cost_usd=1)
            self.assertEqual(classify.call_count, 6)
            again = cap_sweep.evaluate(directory, self.root, "gpt-6.2-sol",
                                       environment={}, max_cost_usd=1)
            self.assertEqual(classify.call_count, 6)
        self.assertTrue(report["complete"] and again["complete"])
        self.assertEqual(report["arms"]["16000"]["confusion"], {"ham_as_spam": 1, "spam_as_spam": 1})
        self.assertEqual(report["changes_vs_4000"]["32000"]["paired"], 2)

    def test_blocks_on_ambiguous_failure_without_retry(self):
        directory = self.plan_dir()
        error = ProviderError("transport_error", ambiguous=True, retryable=True)
        with patch.object(cap_sweep.providers, "classify", side_effect=error) as classify:
            report = cap_sweep.evaluate(directory, self.root, "gpt-6.2-sol",
                                        environment={}, max_cost_usd=1)
            again = cap_sweep.evaluate(directory, self.root, "gpt-6.2-sol",
                                       environment={}, max_cost_usd=1)
        self.assertEqual(classify.call_count, 1)
        self.assertEqual(report["blocked_reason"], "provider_failure")
        self.assertEqual(again["blocked_reason"], "unresolved_failed_attempt")

    def test_503_without_usage_is_retried_and_resumable(self):
        directory = self.plan_dir()
        error = ProviderError("http_error", status_code=503, ambiguous=True, retryable=True,
                              retry_after=0)
        outcomes = [error, error, error]
        with patch.object(cap_sweep.providers, "classify", side_effect=outcomes), \
                patch.object(cap_sweep.time, "sleep"):
            report = cap_sweep.evaluate(directory, self.root, "gpt-6.2-sol",
                                        environment={}, max_cost_usd=1)
        self.assertEqual(report["blocked_reason"], "provider_failure")
        with patch.object(cap_sweep.providers, "classify", return_value=self.result) as call:
            again = cap_sweep.evaluate(directory, self.root, "gpt-6.2-sol",
                                       environment={}, max_cost_usd=1)
        self.assertEqual(again["blocked_reason"], "retries_exhausted")
        call.assert_not_called()

    def test_one_503_then_success_resumes(self):
        directory = self.plan_dir()
        error = ProviderError("http_error", status_code=503, ambiguous=True, retryable=True)
        with patch.object(cap_sweep.providers, "classify",
                          side_effect=[error] + [self.result] * 6) as call, \
                patch.object(cap_sweep.time, "sleep"):
            report = cap_sweep.evaluate(directory, self.root, "gpt-6.2-sol",
                                        environment={}, max_cost_usd=1)
        self.assertTrue(report["complete"])
        self.assertEqual(call.call_count, 7)

    def test_503_with_usage_is_not_resumable(self):
        self.assertFalse(cap_sweep.resumable({"status_code": 503}, {"input_tokens": 1}))
        self.assertFalse(cap_sweep.resumable({"status_code": 500, "ambiguous": True}, None))
        self.assertTrue(cap_sweep.resumable({"status_code": 503, "ambiguous": True}, None))

    def test_cost_ceiling_stops_before_request(self):
        directory = self.plan_dir()
        with patch.object(cap_sweep.providers, "classify") as classify:
            report = cap_sweep.evaluate(directory, self.root, "gpt-6.2-sol",
                                        environment={}, max_cost_usd=1e-9)
        classify.assert_not_called()
        self.assertEqual(report["blocked_reason"], "cost_ceiling")

    def test_rejects_tampered_inputs(self):
        directory = self.plan_dir()
        (directory / "inputs.jsonl").chmod(0o600)
        (directory / "inputs.jsonl").write_text("{}\n")
        with self.assertRaises(ValueError):
            cap_sweep.load(directory)


if __name__ == "__main__":
    unittest.main()

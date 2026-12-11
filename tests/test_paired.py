import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from hamlet import paired, paired_analysis
from hamlet.domain_mismatch import prepare
from hamlet.providers import ProviderError
import test_acceptance_experiment as fixtures


class PairedTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.AcceptanceExperimentTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.reserve()
        self.fixture = fixture
        self.root = fixture.root
        self.plan = Path(prepare(self.root, fixture.manifest, fixture.snapshot)["plan_path"])
        self.result = {
            "predicted": "ham", "input_tokens": 100, "output_tokens": 9,
            "cached_input_tokens": 0, "reasoning_tokens": 0,
            "uncached_input_tokens": 100, "cache_write_input_tokens": 0,
            "cache_write_short_tokens": 0, "cache_write_long_tokens": 0,
            "estimated_cost_usd": .000145, "usage_complete": True,
            "returned_model": "gpt-6.1-terra", "stop_reason": "completed",
        }

    def run_pairs(self, **kwargs):
        return paired.evaluate(
            self.plan, self.root, models=["gpt-6.1-terra"], environment={"TEST_KEY": "secret"},
            **kwargs)

    def test_latency_and_failed_attempts_are_aggregated_separately_per_arm(self):
        records = [
            {**self.result, "index": index, "source_index": index // 2, "arm": arm,
             "cohort": "random", "expected": "ham", "wall_seconds": seconds}
            for index, (arm, seconds) in enumerate((
                ("baseline", 1), ("domain_mismatch", 10),
                ("baseline", 3), ("domain_mismatch", 30)))
        ]
        attempts = [{"request": {"index": 4, "arm": "baseline"},
                     "may_be_billed": False, "result": None}]
        report = paired.summarize(records, 100, attempts, 6)
        for arm, expected in (("baseline", (2, 2.9)), ("domain_mismatch", (20, 29))):
            timing = report["arms"][arm]["timing"]
            self.assertEqual(timing["request_sample_count"], 2)
            self.assertEqual(timing["mean_request_seconds"], expected[0])
            self.assertEqual(timing["p50_request_seconds"], expected[0])
            self.assertAlmostEqual(timing["p95_request_seconds"], expected[1])
        self.assertEqual(report["arms"]["baseline"]["failed_request_attempts"], 1)
        self.assertEqual(
            report["arms"]["baseline"]["timing"]["journaled_failed_attempts_without_row"], 1)
        self.assertEqual(report["arms"]["domain_mismatch"]["failed_request_attempts"], 0)
        self.assertEqual(report["timing"]["request_sample_count"], 4)
        empty = paired.summarize([], 0, [], 6)
        for arm in paired.ARMS:
            self.assertEqual(empty["arms"][arm]["timing"]["request_sample_count"], 0)
            self.assertIsNone(empty["arms"][arm]["timing"]["p50_request_seconds"])

    def test_exact_paired_inputs_alternating_order_private_journals_and_resume(self):
        calls = []

        def classify(model, system, user, environment):
            self.assertEqual(set(json.loads(user)), {"headers", "body"})
            self.assertNotIn("SECRET_", user)
            self.assertEqual(environment, {"TEST_KEY": "secret"})
            calls.append((system, user))
            return self.result

        with patch.object(paired.providers, "classify", side_effect=classify):
            result = self.run_pairs()
            self.assertEqual(result["status"], "complete")
            self.assertEqual(len(calls), 4)
            self.assertEqual(calls[0][1], calls[1][1])
            self.assertEqual(calls[2][1], calls[3][1])
            self.assertEqual(calls[0][0], calls[3][0])
            self.assertEqual(calls[1][0], calls[2][0])
            again = self.run_pairs()
            self.assertEqual(again["status"], "complete")
            self.assertEqual(len(calls), 4)
        report = result["reports"]["gpt-6.1-terra"]
        self.assertEqual(report["completed"], 4)
        self.assertAlmostEqual(report["cost"]["estimated_cost_usd"], .00058)
        self.assertEqual(report["paired_changes"]["paired_messages"], 2)
        self.assertEqual(report["arms"]["baseline"]["total"], 2)
        self.assertEqual(report["arms"]["domain_mismatch"]["completed"], 2)
        self.assertEqual(report["arms"]["baseline"]["timing"]["request_sample_count"], 2)
        self.assertIsNotNone(report["arms"]["domain_mismatch"]["timing"]["p99_request_seconds"])
        for path in (self.root / "runs").glob("paired-*/*.json"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            text = path.read_text()
            self.assertNotIn("Synthetic body", text)
            self.assertNotIn("secret", text)

    def test_round_two_is_distinct_reverses_order_and_preserves_original_journals(self):
        with patch.object(paired.providers, "classify", return_value=self.result) as classify:
            first = self.run_pairs()
            journal = next((self.root / "runs" / (
                "paired-" + first["reports"]["gpt-6.1-terra"]["run_id"])).glob("row-*.json"))
            before = journal.read_bytes()
            second = self.run_pairs(round_number=2)
            self.assertEqual(classify.call_count, 8)
            self.assertNotEqual(first["progress_path"], second["progress_path"])
            self.assertEqual(journal.read_bytes(), before)
            _, rows = paired.load_plan(self.root, self.plan)
            self.assertNotEqual(paired.schedule(rows, 1)[0]["arm"],
                                paired.schedule(rows, 2)[0]["arm"])

    def test_changed_input_and_reservation_are_rejected_before_provider(self):
        path = self.plan.with_name("inputs.jsonl")
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        with patch.object(paired.providers, "classify") as classify:
            with self.assertRaisesRegex(ValueError, "inputs changed"):
                self.run_pairs()
            classify.assert_not_called()
        path.write_bytes(original)
        (self.root / "acceptance-reservation.json").unlink()
        with patch.object(paired.providers, "classify") as classify:
            with self.assertRaisesRegex(ValueError, "reservation changed"):
                self.run_pairs()
            classify.assert_not_called()

    def test_usage_failures_and_ambiguous_requests_block_without_reissuing(self):
        error = ProviderError("transport_error", ambiguous=True, retryable=True)
        with patch.object(paired.providers, "classify", side_effect=error) as classify:
            result = self.run_pairs()
            self.assertEqual(result["status"], "blocked")
            report = result["reports"]["gpt-6.1-terra"]
            self.assertEqual(report["failed_request_attempts"], 1)
            self.assertFalse(report["cost"]["usage_complete"])
            self.assertEqual(report["cost"]["unknown_usage_attempts"], 1)
            self.run_pairs()
            self.assertEqual(classify.call_count, 1)

    def test_crash_after_recording_failed_attempt_cannot_silently_repeat_billed_work(self):
        real_record = paired._record_attempt

        def interrupted(*args, **kwargs):
            real_record(*args, **kwargs)
            raise RuntimeError("Simulated crash after durable attempt")

        with patch.object(paired.providers, "classify", side_effect=ProviderError(
                "transport_error", ambiguous=True, retryable=True)):
            with patch.object(paired, "_record_attempt", side_effect=interrupted):
                with self.assertRaises(RuntimeError):
                    self.run_pairs()
        with patch.object(paired.providers, "classify") as classify:
            result = self.run_pairs()
            self.assertEqual(result["status"], "blocked")
            classify.assert_not_called()

    def test_explicit_dns_recovery_preserves_prefix_settings_and_uncertain_billing(self):
        error = ProviderError("transport_error", ambiguous=True, retryable=True, cause="dns")
        real_hash = paired._hash_file

        def old_runner(path):
            return "a" * 64 if Path(path) == Path(paired.__file__) else real_hash(path)

        with patch.object(paired, "_hash_file", side_effect=old_runner):
            with patch.object(paired.providers, "classify", side_effect=[self.result, error]):
                first = self.run_pairs()
        run_id = first["reports"]["gpt-6.1-terra"]["run_id"]
        directory = self.root / "runs" / f"paired-{run_id}"
        prefix = (directory / "row-0000.json").read_bytes()
        parameters = (directory / "parameters.json").read_bytes()
        attempt = next(directory.glob("attempt-*.json"))
        failed_bytes = attempt.read_bytes()
        with patch.object(paired.providers, "classify") as classify:
            blocked = self.run_pairs(resume_run=run_id)
            self.assertEqual(blocked["status"], "blocked")
            classify.assert_not_called()
        with patch.object(paired.providers, "classify", return_value=self.result) as classify:
            recovered = self.run_pairs(resume_run=run_id, retry_uncertain=True)
            self.assertEqual(recovered["status"], "complete")
            self.assertEqual(classify.call_count, 3)
        report = recovered["reports"]["gpt-6.1-terra"]
        self.assertEqual(report["run_id"], run_id)
        self.assertFalse(report["cost"]["usage_complete"])
        self.assertEqual(report["cost"]["unknown_usage_attempts"], 1)
        self.assertEqual((directory / "row-0000.json").read_bytes(), prefix)
        self.assertEqual((directory / "parameters.json").read_bytes(), parameters)
        self.assertEqual(attempt.read_bytes(), failed_bytes)
        self.assertEqual(len(list(directory.glob("recovery-*.json"))), 1)

    def test_safe_unbilled_rate_limit_is_retried_and_budget_blocks_before_spending(self):
        error = ProviderError("http_error", status_code=429, retryable=True, ambiguous=False)
        with patch.object(paired.providers, "classify", side_effect=[error] + [self.result] * 4):
            with patch.object(paired.time, "sleep"):
                result = self.run_pairs()
        self.assertEqual(result["status"], "complete")
        report = result["reports"]["gpt-6.1-terra"]
        self.assertEqual(report["failed_request_attempts"], 1)
        self.assertTrue(report["cost"]["usage_complete"])
        self.assertAlmostEqual(report["cost"]["estimated_cost_usd"], .00058)
        with patch.object(paired.providers, "classify") as classify:
            result = self.run_pairs(round_number=2, max_cost_usd=.000001)
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["reports"]["gpt-6.1-terra"]["blocked_reason"], "cost_ceiling")
            classify.assert_not_called()

    def test_paired_changes_count_new_ham_errors_and_spam_gains_separately(self):
        rows = []
        for index, (gold, before, after) in enumerate((
                ("ham", "ham", "spam"), ("ham", "spam", "ham"),
                ("spam", "ham", "spam"), ("spam", "spam", "invalid"))):
            for arm, predicted in zip(paired.ARMS, (before, after)):
                rows.append({"source_index": index, "sha256": hashlib.sha256(str(index).encode()).hexdigest(),
                             "expected": gold, "predicted": predicted, "arm": arm, "cohort": "random"})
        summary = paired.paired_changes(rows)
        self.assertEqual(summary["new_ham_false_positives"], 1)
        self.assertEqual(summary["fixed_ham_false_positives"], 1)
        self.assertEqual(summary["new_spam_detections"], 1)
        self.assertEqual(summary["lost_spam_detections"], 1)
        self.assertEqual(len(summary["new_ham_error_sources"]), 1)

    def test_analysis_reconstructs_billing_and_noise_without_pooling_repeated_mail(self):
        def inference(model, system, user, environment):
            gold = "ham" if "reviewed-ham" in json.loads(user)["headers"]["Subject"] else "spam"
            predicted = ("spam" if gold == "ham" and "Additional impersonation check:" in system
                         else gold)
            return {**self.result, "predicted": predicted}

        with patch.object(paired.providers, "classify", side_effect=inference):
            first = self.run_pairs()

        def correct(model, system, user, environment):
            gold = "ham" if "reviewed-ham" in json.loads(user)["headers"]["Subject"] else "spam"
            return {**self.result, "predicted": gold}

        with patch.object(paired.providers, "classify", side_effect=correct):
            self.run_pairs(round_number=2)
        path, result = paired_analysis.analyze(
            self.plan, self.root, models=["gpt-6.1-terra"], rounds=(1, 2))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(result["unique_messages_per_arm"], 2)
        model = result["models"]["gpt-6.1-terra"]
        self.assertEqual(model["run_to_run_noise"]["baseline"]["changed_predictions"], 0)
        self.assertEqual(model["run_to_run_noise"]["domain_mismatch"]["changed_ham_predictions"], 1)
        self.assertFalse(model["rounds"]["1"]["repeat_assessment"]["advance_rule_pass"])
        directory = self.root / "runs" / ("paired-" + first["reports"]["gpt-6.1-terra"]["run_id"])
        journal = directory / "row-0000.json"
        row = json.loads(journal.read_text())
        row["predicted"] = "spam" if row["predicted"] == "ham" else "ham"
        journal.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError, "does not match journals"):
            paired_analysis.analyze(self.plan, self.root, models=["gpt-6.1-terra"])

    def test_small_potential_benefit_requests_one_full_repeat_but_no_gain_does_not(self):
        baseline = {"confusion": {"ham_as_spam": 1, "spam_as_spam": 99},
                    "invalid_or_failed": 0, "spam_recall": .99}
        variant = {**baseline, "confusion": {"ham_as_spam": 0, "spam_as_spam": 99}}
        report = {"complete": True, "arms": {"baseline": baseline, "domain_mismatch": variant},
                  "paired_changes": {"fixed_ham_false_positives": 1}}
        self.assertTrue(paired_analysis.repeat_decision(report)["repeat"])
        report["arms"]["domain_mismatch"] = baseline
        self.assertFalse(paired_analysis.repeat_decision(report)["repeat"])

    def test_analysis_preserves_legacy_reports_and_verifies_new_latency_statistics(self):
        with patch.object(paired.providers, "classify", return_value=self.result):
            result = self.run_pairs()
        report = result["reports"]["gpt-6.1-terra"]
        directory = self.root / "runs" / f'paired-{report["run_id"]}'
        report_path = directory / "report.json"
        original = report_path.read_bytes()
        modified = json.loads(original)
        modified["arms"]["baseline"]["timing"]["p99_request_seconds"] += 1
        report_path.write_text(json.dumps(modified))
        with self.assertRaisesRegex(ValueError, "does not match journals"):
            paired_analysis.analyze(self.plan, self.root, models=["gpt-6.1-terra"])
        records = [
            json.loads(path.read_bytes()) for path in sorted(directory.glob("row-*.json"))]
        legacy = json.loads(original)
        legacy.update(paired.summarize(
            records, legacy["timing"]["wall_seconds"], [], len(records),
            latency_statistics=False))
        report_path.write_text(json.dumps(legacy))
        legacy_bytes = report_path.read_bytes()
        _, analysis = paired_analysis.analyze(
            self.plan, self.root, models=["gpt-6.1-terra"])
        self.assertNotIn(
            "request_sample_count",
            analysis["models"]["gpt-6.1-terra"]["rounds"]["1"]["timing"])
        self.assertEqual(report_path.read_bytes(), legacy_bytes)

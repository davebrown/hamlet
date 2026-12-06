import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from hamlet.acceptance import (
    REGISTRY, assert_not_reserved, encoded, freeze_json, load_reservation, reserve,
)
from hamlet.domain_mismatch import messages, prepare
from hamlet.evaluation import evaluate
from hamlet.formatter_audit import audit, compare_inputs, payload_size
from hamlet.hosted import _validate_manifest
from hamlet.label_neighbors import discover
from hamlet.review_ui.app import ReviewApp
from hamlet.store import Store


class AcceptanceExperimentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = Store(self.root)
        self.addCleanup(self.store.close)
        self.rows = []
        self.ham = self.mail("reviewed-ham", partition="development")
        self.spam = self.mail("reviewed-spam", partition="development", label="spam")
        self.unreviewed = self.mail("unreviewed", partition="development")
        self.exposed = self.mail("old-benchmark")
        self.relative = self.mail("old-benchmark-relative")
        self.relative["component_id"] = self.exposed["component_id"]
        self.relative["group_ids"] = self.exposed["group_ids"]
        self.reserved_ham = self.mail("unseen-ham")
        self.reserved_spam = self.mail("unseen-spam", label="spam")
        self.app = ReviewApp(self.root)
        self.app.add_queue("Random fixture", "random", "a", [self.ham, self.spam],
                           {"seed": "fixture", "limit": 2})
        self.store.review("a", self.ham["sha256"], "ham")
        self.store.review("a", self.spam["sha256"], "spam")
        self.split = self.root / "runs" / "split-fixture"
        self.split.mkdir()
        self.manifest = self.split / "manifest.json"
        self.manifest.write_bytes(encoded({"records": self.rows}))
        benchmark = self.split / "benchmark-fixture.json"
        benchmark.write_bytes(encoded({"records": [self.exposed]}))
        directory = self.root / "runs" / "eval-fixture"
        directory.mkdir()
        (directory / "parameters.json").write_text(json.dumps({
            "manifest_sha256": hashlib.sha256(benchmark.read_bytes()).hexdigest()}))
        self.snapshot = self.root / "runs" / "labels.json"
        self.freeze_labels()

    def mail(self, name, *, partition="test", label="ham"):
        raw = (f"From: Sender <sender@example.invalid>\r\n"
               f"To: reader@example.invalid\r\nReply-To: replies@partner.invalid\r\n"
               f"Subject: {name}\r\nX-Spam-Status: SECRET_FILTER\r\n"
               f"X-Label: SECRET_LABEL\r\n\r\nSynthetic body for {name}").encode()
        sha = self.store.add("a", "INBOX" if label == "ham" else "spam", "1",
                             len(self.rows) + 1, "2026-01-01", raw)
        row = {"account": "a", "sha256": sha, "effective_sha256": sha,
               "content_identity": sha, "component_id": sha, "group_ids": [sha],
               "partition": partition, "label": label, "normalization_status": "unchanged",
               "effective_path": str(self.store.message_path(sha))}
        self.rows.append(row)
        return row

    def freeze_labels(self):
        self.snapshot.write_bytes(encoded({
            "kind": "human-label-audit",
            "records": [dict(row) for row in self.store.db.execute("SELECT * FROM active_reviews")],
            "review_history": [dict(row) for row in self.store.db.execute("SELECT * FROM reviews ORDER BY id")],
        }))

    def reserve(self):
        return reserve(self.root, self.manifest, self.snapshot)

    def test_reservation_never_opens_mail_excludes_seen_families_and_is_immutable(self):
        self.store.message_path(self.reserved_ham["sha256"]).unlink()
        before = list(self.store.db.iterdump())
        result = self.reserve()
        self.assertEqual(result["reserved_sources"], 2)
        self.assertEqual(result["provisional_labels"], {"ham": 1, "spam": 1})
        reservation = load_reservation(self.root)
        self.assertEqual({row["sha256"] for row in reservation["records"]},
                         {self.reserved_ham["sha256"], self.reserved_spam["sha256"]})
        self.assertTrue(all("label" not in row for row in reservation["records"]))
        self.assertEqual(list(self.store.db.iterdump()), before)
        self.assertEqual(self.reserve(), result)
        path = Path(result["manifest_path"])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root / REGISTRY).stat().st_mode & 0o777, 0o600)
        with self.assertRaisesRegex(ValueError, "differs"):
            freeze_json(path, {"replacement": True})

    def test_guards_block_sources_copies_components_and_groups_before_mail_or_model_access(self):
        self.reserve()
        for field in ("sha256", "effective_sha256", "content_identity", "component_id", "group_ids"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Reserved"):
                assert_not_reserved(self.root, [{field: self.reserved_ham[field]}])
        assert_not_reserved(self.root, [self.ham, self.spam])
        with self.assertRaisesRegex(ValueError, "Reserved"):
            self.app.add_queue("Forbidden", "random", "a", [self.reserved_ham],
                               {"seed": "forbidden", "limit": 1})
        benchmark = self.root / "reserved-test.json"
        benchmark.write_bytes(encoded({"records": [self.reserved_ham, self.reserved_spam]}))
        self.store.message_path(self.reserved_ham["sha256"]).unlink()
        with patch("hamlet.evaluation.local_json") as network:
            with self.assertRaisesRegex(ValueError, "Reserved"):
                evaluate(benchmark, self.root, per_label=1)
            network.assert_not_called()
        with self.assertRaisesRegex(ValueError, "Reserved"):
            _validate_manifest(benchmark, self.root)
        changed = self.root / "wrong-development-split.json"
        changed.write_bytes(encoded({"records": [{**row, "partition": "development"} for row in self.rows]}))
        with self.assertRaisesRegex(ValueError, "Reserved"):
            discover(self.root, changed, "a", [self.ham["sha256"]])

    def test_unknown_exposure_or_stale_snapshot_prevents_reservation(self):
        path = self.root / "runs" / "eval-fixture" / "parameters.json"
        original = path.read_bytes()
        path.write_text(json.dumps({"manifest_sha256": "f" * 64}))
        with self.assertRaisesRegex(ValueError, "unknown manifest"):
            self.reserve()
        path.write_bytes(original)
        self.store.review("a", self.ham["sha256"], "spam")
        with self.assertRaisesRegex(ValueError, "Review history differs"):
            self.reserve()

    def test_tampered_reservation_fails_closed(self):
        result = self.reserve()
        path = Path(result["manifest_path"])
        path.write_bytes(path.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "integrity"):
            assert_not_reserved(self.root, [self.ham])

    def test_private_artifacts_cannot_escape_data_root(self):
        outside = self.root.parent / "outside-acceptance-artifact.json"
        for operation in (reserve, prepare):
            with self.subTest(operation=operation.__name__), self.assertRaisesRegex(
                    ValueError, "private data root"):
                operation(self.root, outside, self.snapshot)
        (self.root / REGISTRY).symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "private data root"):
            assert_not_reserved(self.root, [self.ham])

    def test_prepared_pairs_have_identical_inputs_and_no_label_leak_or_network_calls(self):
        self.reserve()
        self.store.message_path(self.reserved_ham["sha256"]).unlink()
        with patch("socket.create_connection", side_effect=AssertionError("No network")):
            result = prepare(self.root, self.manifest, self.snapshot)
        plan_path = Path(result["plan_path"])
        plan = json.loads(plan_path.read_bytes())
        inputs = plan_path.with_name("inputs.jsonl")
        rows = [json.loads(line) for line in inputs.read_text().splitlines()]
        self.assertEqual(result["messages"], 2)
        self.assertEqual(result["requests_per_model"], 4)
        self.assertEqual({row["sha256"] for row in rows}, {self.ham["sha256"], self.spam["sha256"]})
        self.assertEqual(plan["status"], "prepared-not-run")
        self.assertEqual(plan["execution_policy"]["model_calls_made"], 0)
        self.assertEqual(len(plan["cohorts"]), 1)
        for row in rows:
            baseline, variant = (messages(plan, row, arm) for arm in ("baseline", "domain_mismatch"))
            self.assertEqual(baseline[1], variant[1])
            self.assertNotEqual(baseline[0], variant[0])
            data = json.loads(baseline[1]["content"])
            self.assertEqual(data["headers"]["Reply-To"], "replies@partner.invalid")
            self.assertEqual(set(data), {"headers", "body"})
            self.assertNotIn("SECRET_", json.dumps(baseline))
            self.assertEqual(set(baseline[1]), {"role", "content"})
        self.assertEqual(hashlib.sha256(inputs.read_bytes()).hexdigest(), plan["inputs_sha256"])
        self.assertEqual(prepare(self.root, self.manifest, self.snapshot), result)
        for path in (inputs, plan_path):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_preparation_requires_reservation_and_rejects_changed_split_and_tampered_development(self):
        with self.assertRaisesRegex(ValueError, "Reserve"):
            prepare(self.root, self.manifest, self.snapshot)
        self.reserve()
        self.manifest.write_bytes(self.manifest.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "frozen development split"):
            prepare(self.root, self.manifest, self.snapshot)
        self.manifest.write_bytes(encoded({"records": self.rows}))
        self.store.message_path(self.ham["sha256"]).write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "integrity"):
            prepare(self.root, self.manifest, self.snapshot)

    def test_formatter_audit_is_offline_reproducible_private_and_never_opens_reserved_mail(self):
        self.reserve()
        prepared = prepare(self.root, self.manifest, self.snapshot)
        plan = Path(prepared["plan_path"])
        original_inputs = plan.with_name("inputs.jsonl").read_bytes()
        self.store.message_path(self.reserved_ham["sha256"]).unlink()
        before = list(self.store.db.iterdump())
        with patch("socket.create_connection", side_effect=AssertionError("No network")), \
                patch("hamlet.providers.classify") as classify:
            result = audit(self.root, plan, self.snapshot)
            self.assertEqual(audit(self.root, plan, self.snapshot), result)
            classify.assert_not_called()
        self.assertEqual(result["messages"], 2)
        self.assertEqual(result["model_calls"], 0)
        self.assertEqual(result["summary"]["changed"], 0)
        self.assertEqual(result["summary"]["avoidable_body_chars_removed"], 0)
        for sizes in result["payload_bytes"].values():
            self.assertEqual(sizes["paired_total"], sizes["legacy"] + sizes["candidate"])
            self.assertEqual(sizes["paired_requests"], 4)
        report_path = Path(result["report_path"])
        report = json.loads(report_path.read_bytes())
        self.assertEqual(report["input_fingerprints"]["legacy"], report["input_fingerprints"]["candidate"])
        self.assertIsNone(report["label_policy_version"])
        self.assertEqual(report["acceptance_email_reads"], 0)
        self.assertEqual(plan.with_name("inputs.jsonl").read_bytes(), original_inputs)
        self.assertEqual(list(self.store.db.iterdump()), before)
        for path in (report_path, report_path.with_name("inputs.jsonl")):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_formatter_audit_rejects_missing_labels_unsupported_models_and_tampered_mail(self):
        self.reserve()
        prepared = prepare(self.root, self.manifest, self.snapshot)
        path = self.snapshot.with_name("missing-labels.json")
        path.write_bytes(encoded({"kind": "human-label-audit", "records": []}))
        with self.assertRaisesRegex(ValueError, "Every development source"):
            audit(self.root, prepared["plan_path"], path)
        with self.assertRaisesRegex(ValueError, "distinct supported"):
            audit(self.root, prepared["plan_path"], self.snapshot, models=[])
        self.store.message_path(self.ham["sha256"]).write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "integrity"):
            audit(self.root, prepared["plan_path"], self.snapshot)

    def test_formatter_audit_identifies_avoidable_loss_and_nonprefix_changes(self):
        legacy = json.dumps({"headers": {}, "body": "abcdefghij"})
        candidate = json.dumps({"headers": {}, "body": "abc"})
        comparison = compare_inputs(legacy, candidate, 100)
        self.assertEqual(comparison["body_change"], "shortened-prefix")
        self.assertEqual(comparison["body_chars_removed"], 7)
        self.assertEqual(comparison["avoidable_body_chars_removed"], 7)
        comparison = compare_inputs(legacy, json.dumps({"headers": {}, "body": "different"}), 100)
        self.assertEqual(comparison["body_change"], "nonprefix-change")
        legacy = json.dumps({"headers": {}, "body": "This email must be viewed in HTML mode."})
        comparison = compare_inputs(legacy, candidate, 100)
        self.assertEqual(comparison["body_change"], "placeholder-replaced")

    def test_offline_payload_measurement_matches_actual_provider_request_encoding(self):
        from hamlet.providers import classify

        for model in ("gpt-6.2-sol", "claude-haiku-5-5"):
            with self.subTest(model=model), patch("hamlet.providers.request.build_opener") as opener:
                opener.return_value.open.return_value.__enter__.return_value.read.return_value = b"{}"
                system, user = "Classify safely.", '{"body":"Quoted \\"text\\" and \\n escapes."}'
                classify(model, system, user, {
                    "OPENAI_API_KEY": "synthetic", "ANTHROPIC_API_KEY": "synthetic"})
                request = opener.return_value.open.call_args.args[0]
                self.assertEqual(payload_size(model, system, user), len(request.data))

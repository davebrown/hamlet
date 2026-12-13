import hashlib
import http.client
import json
from pathlib import Path
import re
import tempfile
import threading
import unittest
from unittest.mock import patch

from hamlet.acceptance import KIND, REGISTRY, digest, encoded, freeze_json
from hamlet.domain_mismatch import prepare as prepare_plan
from hamlet.marketing_review import (
    POLICY_VERSION, prepare, screening_reasons, validate_context,
)
from hamlet.paired import load_plan
from hamlet.review_ui.app import Conflict, ReviewApp
from hamlet.review_ui.__main__ import create_server
from hamlet.store import Store


CONTEXT = {"commercial_offer": "yes", "vendor_relationship": "unknown", "unsubscribed": "unknown"}


class MarketingReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = Store(self.root)
        self.addCleanup(self.store.close)
        self.rows = []
        self.sale = self.mail(b"Subject: Weekend sale\r\n\r\nSave 20% on your next purchase.")
        self.alternative = self.mail(
            b"Subject: News\r\nContent-Type: multipart/alternative; boundary=x\r\n\r\n"
            b"--x\r\nContent-Type: text/plain\r\n\r\nSee the HTML version.\r\n"
            b"--x\r\nContent-Type: text/html\r\n\r\n<p>Shop now</p>\r\n--x--", label="spam")
        self.list_mail = self.mail(b"Subject: Update\r\nList-Unsubscribe: <mailto:leave@example.invalid>"
                                   b"\r\n\r\nA message from an organization.")
        self.receipt = self.mail(b"Subject: Receipt\r\n\r\nYour order has been delivered.")
        self.personal = self.mail(b"Subject: Meeting\r\n\r\nSee you tomorrow.")
        self.mail(b"Subject: Exclusive offer\r\n\r\nBuy now!", reviewed=False)
        self.reserved = self.mail(b"Subject: Private sale\r\n\r\nBuy now!",
                                  partition="test", reviewed=False)
        split = self.root / "runs" / "split-fixture"
        split.mkdir()
        manifest = split / "manifest.json"
        manifest.write_bytes(encoded({"records": self.rows}))
        reservation = {
            "kind": KIND, "records": [self.reserved],
            "split_manifest_path": str(manifest.relative_to(self.root)),
            "split_manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        }
        reservation_path = self.root / "runs" / "acceptance-fixture" / "manifest.json"
        freeze_json(reservation_path, reservation)
        freeze_json(self.root / REGISTRY, {
            "manifest_path": str(reservation_path.relative_to(self.root)),
            "manifest_sha256": digest(reservation),
        })
        snapshot = self.root / "runs" / "labels.json"
        snapshot.write_bytes(encoded({
            "kind": "human-label-audit",
            "records": [dict(row) for row in self.store.db.execute("SELECT * FROM active_reviews")],
        }))
        self.plan = Path(prepare_plan(self.root, manifest, snapshot)["plan_path"])
        self.app = ReviewApp(self.root)

    def mail(self, raw, *, label="ham", partition="development", reviewed=True):
        sha = self.store.add("a", "INBOX", "1", len(self.rows) + 1, "2026-01-01", raw)
        row = {
            "account": "a", "sha256": sha, "effective_sha256": sha,
            "component_id": sha, "content_identity": sha, "group_ids": [sha],
            "normalization_status": "unchanged", "partition": partition, "label": label,
        }
        self.rows.append(row)
        if reviewed:
            self.store.review("a", sha, label)
        return row

    def test_selection_is_offline_reproducible_guarded_and_does_not_change_reviews(self):
        self.store.message_path(self.reserved["sha256"]).unlink()
        before = list(self.store.db.iterdump())
        with patch("socket.create_connection", side_effect=AssertionError("No network")):
            result = prepare(self.root, self.plan)
            self.assertEqual(prepare(self.root, self.plan), result)
        self.assertEqual(result["screened_messages"], 5)
        self.assertEqual(result["selected_messages"], 3)
        self.assertNotIn("queue_id", result)
        report_path = Path(result["report_path"])
        report = json.loads(report_path.read_bytes())
        self.assertEqual({row["sha256"] for row in report["records"]},
                         {row["sha256"] for row in (self.sale, self.alternative, self.list_mail)})
        self.assertTrue(all(row["partition"] == "development" for row in report["records"]))
        self.assertNotIn("label", report["records"][0])
        self.assertEqual(list(self.store.db.iterdump()), before)
        self.assertEqual(report_path.stat().st_mode & 0o777, 0o600)

    def test_queue_requires_context_and_body_preserves_history_and_resumes_after_decision(self):
        result = prepare(self.root, self.plan, create_queue=True)
        queue = result["queue_id"]
        item = self.app.state(queue)["current"]
        self.assertTrue(item["require_marketing_context"])
        self.assertTrue(item["require_body"])
        self.assertNotIn("label", item)
        with self.assertRaisesRegex(ValueError, "Open the body"):
            self.app.decide(queue, item["position"], "unsure",
                            expected_review_id=item["expected_review_id"], marketing_context=CONTEXT)
        self.app.body(queue, item["position"])
        with self.assertRaisesRegex(ValueError, "context"):
            self.app.decide(queue, item["position"], "ham",
                            expected_review_id=item["expected_review_id"])
        self.app.decide(queue, item["position"], "ham", "Recipient context",
                        expected_review_id=item["expected_review_id"], marketing_context=CONTEXT)
        state = self.app.state(queue)
        self.assertEqual(next(row for row in state["queues"] if row["id"] == queue)["done"], 1)
        review_id = state["undo_review_id"]
        with self.app.connection() as db:
            note = json.loads(db.execute("SELECT note FROM reviews WHERE id=?", (review_id,)).fetchone()[0])
            self.assertEqual(note["marketing_context"], CONTEXT)
            self.assertEqual(note["classification_policy_version"], POLICY_VERSION)
            self.assertEqual(note["supersedes_review_id"], item["expected_review_id"])
            self.assertIsNotNone(db.execute(
                "SELECT 1 FROM active_reviews WHERE id=?", (item["expected_review_id"],)).fetchone())
        self.assertEqual(prepare(self.root, self.plan, create_queue=True), result)
        with self.assertRaises(Conflict):
            self.app.decide(queue, item["position"], "spam",
                            expected_review_id=item["expected_review_id"], marketing_context=CONTEXT)
        self.app.undo(queue, review_id)
        restored = self.app.state(queue)["current"]
        self.assertEqual(restored["position"], item["position"])
        self.assertEqual(restored["expected_review_id"], item["expected_review_id"])

    def test_context_answers_are_validated_without_automatically_choosing_a_label(self):
        self.assertEqual(validate_context(CONTEXT), CONTEXT)
        for invalid in (None, {}, {**CONTEXT, "vendor_relationship": False},
                        {**CONTEXT, "extra": "yes"},
                        {**CONTEXT, "vendor_relationship": "not-applicable"}):
            with self.subTest(context=invalid), self.assertRaises(ValueError):
                validate_context(invalid)
        context = {"commercial_offer": "no", "vendor_relationship": "not-applicable",
                   "unsubscribed": "not-applicable"}
        self.assertEqual(validate_context(context), context)

    def test_ham_and_spam_can_skip_body_but_require_context_and_record_unopened_provenance(self):
        queue = prepare(self.root, self.plan, create_queue=True)["queue_id"]
        item = self.app.state(queue)["current"]
        self.assertEqual(item["labels_without_body"], ["ham", "spam"])
        with self.assertRaisesRegex(ValueError, "Open the body"):
            self.app.decide(queue, item["position"], "unsure",
                            expected_review_id=item["expected_review_id"], marketing_context=CONTEXT)
        for label in ("ham", "spam"):
            with self.subTest(label=label):
                with self.assertRaisesRegex(ValueError, "context"):
                    self.app.decide(queue, item["position"], label,
                                    expected_review_id=item["expected_review_id"])
                self.app.decide(queue, item["position"], label,
                                expected_review_id=item["expected_review_id"],
                                marketing_context=CONTEXT)
                state = self.app.state(queue)
                with self.app.connection() as db:
                    row = db.execute("SELECT label,note FROM reviews WHERE id=?",
                                     (state["undo_review_id"],)).fetchone()
                    self.assertEqual(row["label"], label)
                    self.assertFalse(json.loads(row["note"])["body_opened"])
                self.app.undo(queue, state["undo_review_id"])
                self.assertEqual(self.app.state(queue)["current"]["position"], item["position"])

    def test_sample_remaining_skips_decided_items_and_is_reproducible(self):
        from hamlet.marketing_review import sample_remaining

        queue = prepare(self.root, self.plan, create_queue=True)["queue_id"]
        item = self.app.state(queue)["current"]
        with self.app.connection() as db:
            total = db.execute("SELECT COUNT(*) FROM review_ui_items WHERE queue_id=?",
                               (queue,)).fetchone()[0]
            first = db.execute("SELECT sha256 FROM review_ui_items WHERE queue_id=? AND position=?",
                               (queue, item["position"])).fetchone()[0]
        self.app.decide(queue, item["position"], "spam",
                        expected_review_id=item["expected_review_id"], marketing_context=CONTEXT)
        result = sample_remaining(self.root, queue, limit=100)
        self.assertEqual(result["remaining"], total - 1)
        self.assertEqual(result["sampled"], total - 1)
        self.assertEqual(sample_remaining(self.root, queue, limit=100), result)
        sample = result["queue_id"]
        with self.app.connection() as db:
            shas = {row[0] for row in db.execute(
                "SELECT sha256 FROM review_ui_items WHERE queue_id=?", (sample,))}
        self.assertNotIn(first, shas)
        current = self.app.state(sample)["current"]
        self.assertTrue(current["require_marketing_context"])
        self.app.decide(sample, current["position"], "ham",
                        expected_review_id=current["expected_review_id"], marketing_context=CONTEXT)
        with self.assertRaisesRegex(ValueError, "original"):
            sample_remaining(self.root, sample)

    def test_marketing_unsure_rereview_keeps_context_required_and_prior_annotations(self):
        queue = prepare(self.root, self.plan, create_queue=True)["queue_id"]
        item = self.app.state(queue)["current"]
        self.app.body(queue, item["position"])
        self.app.decide(queue, item["position"], "unsure",
                        expected_review_id=item["expected_review_id"], marketing_context=CONTEXT)
        original_review = self.app.state(queue)["undo_review_id"]
        another = self.app.review_unsure(queue)
        state = self.app.state(another)
        self.assertEqual(next(row for row in state["queues"] if row["id"] == another)["total"], 1)
        self.assertTrue(state["current"]["require_marketing_context"])
        self.app.body(another, 0)
        self.app.decide(another, 0, "spam", expected_review_id=original_review,
                        marketing_context={**CONTEXT, "vendor_relationship": "no"})
        with self.app.connection() as db:
            old = json.loads(db.execute(
                "SELECT note FROM reviews WHERE id=?", (original_review,)).fetchone()[0])
            self.assertEqual(old["marketing_context"]["vendor_relationship"], "unknown")
        self.assertEqual(prepare(self.root, self.plan, create_queue=True)["queue_id"], queue)

    def test_screening_ignores_attachments_but_keeps_transactional_false_positives_for_review(self):
        reasons, _ = screening_reasons(
            b"Subject: Receipt\r\n\r\nYour order arrived. Unsubscribe from future marketing.")
        self.assertIn("list-or-opt-out-text", reasons)
        raw = (b"Subject: Meeting\r\nContent-Type: multipart/mixed; boundary=x\r\n\r\n"
               b"--x\r\nContent-Type: text/plain\r\n\r\nSee you tomorrow.\r\n"
               b"--x\r\nContent-Type: text/plain\r\nContent-Disposition: attachment\r\n\r\n"
               b"Sale! Shop now! Unsubscribe\r\n--x--")
        self.assertEqual(screening_reasons(raw)[0], [])

    def test_integrity_and_full_identity_alias_guards_run_before_screening(self):
        plan, inputs = load_plan(self.root, self.plan)
        for field in ("component_id", "content_identity", "group_ids"):
            alias = {**self.sale, field: self.reserved[field]}
            with self.subTest(field=field), \
                    patch("hamlet.marketing_review.load_plan", return_value=(plan, inputs)), \
                    patch("hamlet.marketing_review.manifest_records",
                          return_value=iter([alias, self.alternative, self.list_mail,
                                             self.receipt, self.personal])), \
                    patch("hamlet.marketing_review.screening_reasons") as screen:
                with self.assertRaisesRegex(ValueError, "Reserved"):
                    prepare(self.root, self.plan)
                screen.assert_not_called()
        self.store.message_path(self.sale["sha256"]).write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "integrity"):
            prepare(self.root, self.plan)

    def test_http_endpoint_requires_and_persists_marketing_context(self):
        queue = prepare(self.root, self.plan, create_queue=True)["queue_id"]
        server = create_server(self.app, 0)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(client.close)
        client.request("GET", "/")
        token = re.search(r'name="hamlet-token" content="([^"]+)"',
                          client.getresponse().read().decode())[1]
        item = self.app.state(queue)["current"]
        self.app.body(queue, item["position"])
        decision = {"queue_id": queue, "position": item["position"], "label": "unsure",
                    "expected_review_id": item["expected_review_id"]}
        headers = {"Content-Type": "application/json", "X-Hamlet-Token": token}
        client.request("POST", "/api/decision", json.dumps(decision), headers)
        response = client.getresponse()
        self.assertEqual(response.status, 400)
        response.read()
        client.request("POST", "/api/decision",
                       json.dumps({**decision, "marketing_context": CONTEXT}), headers)
        response = client.getresponse()
        self.assertEqual(response.status, 200)
        state = json.loads(response.read())
        self.assertEqual(next(row for row in state["queues"] if row["id"] == queue)["done"], 1)

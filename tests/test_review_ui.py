import hashlib
import http.client
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
import unittest

from hamlet.cli import parser, run
from hamlet.review_ui.app import Conflict, ReviewApp
from hamlet.review_ui.__main__ import create_server
from hamlet.review_ui.viewer import review_body
from hamlet.store import Store


class ReviewUITests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        store = Store(self.root)
        self.samples = []
        for i in range(5):
            raw = (f"From: Sender <sender@example.invalid>\r\n"
                   f"Subject: <script>synthetic {i}</script>\r\n"
                   f"Date: Fri, 27 Nov 2026 10:00:00 +0000\r\n\r\n"
                   f"Private synthetic body {i}").encode()
            digest = store.add("a", "INBOX", "1", i, "2026-11-27", raw)
            self.samples.append({
                "account": "a", "sha256": digest, "effective_sha256": digest,
                "label": "ham", "partition": "test" if i < 2 else "development",
                "normalization_status": "unchanged",
            })
        store.close()
        self.app = ReviewApp(self.root)
        self.queue = self.app.add_queue("Test queue", "disagreements", "a", self.samples,
                                        {"manifest": "synthetic"})

    def test_subject_first_decisions_resume_and_append_only_undo(self):
        first = self.app.state(self.queue)
        self.assertIn("<script>", first["current"]["subject"])
        self.assertNotIn("body", first["current"])
        self.assertNotIn("label", first["current"])
        self.app.decide(self.queue, 0, "spam", "Synthetic review")
        state = ReviewApp(self.root).state(self.queue)
        self.assertEqual(state["current"]["position"], 1)
        self.assertEqual(state["queues"][0]["counts"]["spam"], 1)
        with self.app.connection() as db:
            row = db.execute("SELECT * FROM reviews").fetchone()
            self.assertFalse(json.loads(row["note"])["body_opened"])
        self.app.undo(self.queue, state["undo_review_id"])
        state = self.app.state(self.queue)
        self.assertEqual(state["current"]["position"], 0)
        self.assertEqual(state["queues"][0]["done"], 0)
        with self.app.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM review_retractions").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM active_reviews").fetchone()[0], 0)
        store = Store(self.root)
        try:
            snapshot = json.loads(store.snapshot().read_text())
            self.assertEqual(len(snapshot["reviews"]), 1)
            self.assertEqual(len(snapshot["review_retractions"]), 1)
            selection = run(parser({}).parse_args(
                ["corpus", "review", "--account", "a", "--limit", "10"]), store)
            self.assertEqual(selection["population"], 5)
        finally:
            store.close()

    def test_body_is_on_demand_integrity_checked_and_provenance_recorded(self):
        body = self.app.body(self.queue, 0)
        self.assertIn("Private synthetic body", body["text"])
        self.app.decide(self.queue, 0, "ham")
        with self.app.connection() as db:
            note = json.loads(db.execute("SELECT note FROM reviews").fetchone()[0])
            self.assertTrue(note["body_opened"])
        sample = self.samples[1]
        path = self.root / "messages" / sample["sha256"][:2] / (sample["sha256"] + ".eml")
        path.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.app.body(self.queue, 1)

    def test_address_headers_use_verified_effective_original_without_opening_body(self):
        raw = (b"From: Original <original@example.invalid>\r\n"
               b"To: First <first@example.invalid>,\r\n"
               b" Second <second@example.invalid>\r\n"
               b"Reply-To: Replies <replies@example.invalid>,\r\n"
               b" Other Replies <other-replies@example.invalid>\r\n"
               b"Subject: Effective original\r\n\r\nPrivate original body")
        digest = hashlib.sha256(raw).hexdigest()
        path = self.root / "derived" / digest[:2] / (digest + ".eml")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        sample = {**self.samples[0], "effective_sha256": digest, "normalization_status": "unwrapped"}
        queue = self.app.add_queue("To header", "disagreements", "a", [sample], {"test": "recipient"})
        current = self.app.state(queue)["current"]
        self.assertEqual(current["recipient"],
                         "First <first@example.invalid>, Second <second@example.invalid>")
        self.assertEqual(current["reply_to"],
                         "Replies <replies@example.invalid>, Other Replies <other-replies@example.invalid>")
        self.assertNotIn("body", current)
        with self.app.connection() as db:
            self.assertEqual(db.execute(
                "SELECT body_opened FROM review_ui_items WHERE queue_id=?", (queue,)).fetchone()[0], 0)
        self.assertEqual(self.app.state(self.queue)["current"]["recipient"], "(No To header)")
        self.assertEqual(self.app.state(self.queue)["current"]["reply_to"], "")
        path.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.app.state(queue)

    def test_stale_tabs_do_not_duplicate_reviews_or_undo_newer_work(self):
        self.app.decide(self.queue, 0, "ham")
        review_id = self.app.state(self.queue)["undo_review_id"]
        with self.assertRaises(Conflict):
            self.app.decide(self.queue, 0, "spam")
        store = Store(self.root)
        try:
            store.review("a", self.samples[0]["sha256"], "spam", "Different reviewer")
        finally:
            store.close()
        with self.assertRaises(Conflict):
            self.app.undo(self.queue, review_id)
        with self.app.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 2)

    def test_random_queue_is_seeded_persistent_and_excludes_existing_reviews(self):
        self.app.decide(self.queue, 0, "ham")
        first = self.app.add_queue("Random", "random", "a", self.samples,
                                   {"seed": "fixed", "limit": 3})
        with self.app.connection() as db:
            sources = [r[0] for r in db.execute(
                "SELECT sha256 FROM review_ui_items WHERE queue_id=? ORDER BY position", (first,))]
        self.assertEqual(len(sources), 3)
        self.assertNotIn(self.samples[0]["sha256"], sources)
        self.app.decide(first, 0, "unsure")
        self.assertEqual(self.app.add_queue("Random", "random", "a", self.samples,
                                           {"seed": "fixed", "limit": 3}), first)
        with self.app.connection() as db:
            again = [r[0] for r in db.execute(
                "SELECT sha256 FROM review_ui_items WHERE queue_id=? ORDER BY position", (first,))]
        self.assertEqual(sources, again)

    def test_unsure_rereview_preserves_completed_queues_and_undo_restores_prior_label(self):
        for i, label in enumerate(("ham", "unsure", "spam", "unsure", "ham")):
            self.app.decide(self.queue, i, label)
        original = self.app.state(self.queue)
        self.assertEqual(original["queues"][0]["done"], 5)
        self.assertEqual(original["unsure_count"], 2)
        rereview = self.app.review_unsure(self.queue)
        self.assertEqual(self.app.review_unsure(self.queue), rereview)
        state = self.app.state(rereview)
        selected = next(q for q in state["queues"] if q["id"] == rereview)
        self.assertEqual((selected["total"], selected["done"]), (2, 0))
        item = state["current"]
        previous_id = item["expected_review_id"]
        self.assertIsInstance(previous_id, int)
        self.app.body(rereview, item["position"])
        self.app.decide(rereview, item["position"], "ham", "Resolved on another pass",
                        expected_review_id=previous_id)
        state = ReviewApp(self.root).state(rereview)
        self.assertEqual(state["unsure_count"], 1)
        self.assertNotEqual(state["current"]["position"], item["position"])
        self.assertEqual(next(q for q in state["queues"] if q["id"] == self.queue)["done"], 5)
        with self.app.connection() as db:
            original_review = db.execute(
                "SELECT label FROM reviews WHERE id=?", (previous_id,)).fetchone()
            self.assertEqual(original_review["label"], "unsure")
            note = json.loads(db.execute(
                "SELECT note FROM reviews WHERE id=?", (state["undo_review_id"],)).fetchone()[0])
            self.assertEqual(note["supersedes_review_id"], previous_id)
            self.assertTrue(note["body_opened"])
        self.app.undo(rereview, state["undo_review_id"])
        restored = self.app.state(rereview)
        self.assertEqual(restored["current"]["expected_review_id"], previous_id)
        self.assertEqual(restored["unsure_count"], 2)
        self.assertEqual(next(q for q in restored["queues"] if q["id"] == rereview)["done"], 0)

    def test_unsure_can_remain_unsure_without_looping_and_start_another_pass(self):
        self.app.decide(self.queue, 0, "unsure")
        rereview = self.app.review_unsure(self.queue)
        item = self.app.state(rereview)["current"]
        self.app.decide(rereview, item["position"], "unsure",
                        expected_review_id=item["expected_review_id"])
        state = ReviewApp(self.root).state(rereview)
        self.assertIsNone(state["current"])
        self.assertEqual(state["unsure_count"], 1)
        self.assertEqual(next(q for q in state["queues"] if q["id"] == rereview)["done"], 1)
        another = self.app.review_unsure(rereview)
        self.assertNotEqual(another, rereview)
        self.assertIsNotNone(self.app.state(another)["current"])

    def test_unsure_rereview_rejects_stale_or_arbitrary_label_replacement(self):
        self.assertEqual(self.app.review_unsure(self.queue), self.queue)
        self.app.decide(self.queue, 0, "unsure")
        rereview = self.app.review_unsure(self.queue)
        item = self.app.state(rereview)["current"]
        with self.assertRaises(Conflict):
            self.app.decide(rereview, item["position"], "ham")
        with self.assertRaises(Conflict):
            self.app.decide(self.queue, 0, "ham",
                            expected_review_id=item["expected_review_id"])
        store = Store(self.root)
        try:
            store.review("a", self.samples[0]["sha256"], "spam", "Resolved elsewhere")
        finally:
            store.close()
        with self.assertRaises(Conflict):
            self.app.decide(rereview, item["position"], "ham",
                            expected_review_id=item["expected_review_id"])
        self.assertIsNone(self.app.state(rereview)["current"])
        self.assertEqual(self.app.state(rereview)["unsure_count"], 0)
        with self.assertRaises(ValueError):
            self.app.review_unsure("not-a-queue")

    def test_preparation_finds_hosted_misses_and_protects_test_partition(self):
        split_path = self.root / "runs" / "split-fixture"
        split_path.mkdir()
        split = split_path / "manifest.json"
        split.write_text(json.dumps({"records": self.samples}))
        benchmark = split_path / "benchmark-fixture.json"
        benchmark.write_text(json.dumps({"records": self.samples[:2], "split_manifest_path": str(split)}))
        digest = hashlib.sha256(benchmark.read_bytes()).hexdigest()
        run_id = "b" * 64
        directory = self.root / "runs" / f"hosted-{run_id}"
        directory.mkdir()
        (directory / "report.json").write_text(json.dumps({
            "complete": True, "run_id": run_id, "parameters": {"manifest_sha256": digest}}))
        for i, sample in enumerate(self.samples[:2]):
            (directory / f"row-{i:04d}.json").write_text(json.dumps({
                **sample, "index": i, "run_id": run_id,
                "expected": "ham", "predicted": "spam" if i == 0 else "ham"}))
        (self.root / "runs" / "hosted-progress.json").write_text(json.dumps({
            "models": {"synthetic": {"run_id": run_id}}}))
        self.app.prepare(limit=10)
        with self.app.connection() as db:
            queues = db.execute("SELECT * FROM review_ui_queues WHERE name!=?", ("Test queue",)).fetchall()
            self.assertEqual(len(queues), 2)
            for queue in queues:
                sources = {r[0] for r in db.execute(
                    "SELECT sha256 FROM review_ui_items WHERE queue_id=?", (queue["id"],))}
                expected = self.samples[:1] if queue["kind"] == "disagreements" else self.samples[2:]
                self.assertEqual(sources, {s["sha256"] for s in expected})

    def test_neighbor_workflow_checks_seeds_before_independent_review_and_undo(self):
        for i, label in enumerate(("spam", "ham", "spam", "ham", "ham")):
            self.app.decide(self.queue, i, label)
        store = Store(self.root)
        try:
            raw = (b"From: Sender <sender@example.invalid>\r\n"
                   b"Subject: <script>synthetic 2</script>\r\n\r\n"
                   b"A different body about the same specific campaign")
            sha = store.add("a", "INBOX", "1", 50, "2026-11-27", raw)
        finally:
            store.close()
        manifest = self.root / "runs" / "neighbor-split.json"
        manifest.write_text(json.dumps({"records": self.samples + [{
            "account": "a", "sha256": sha, "effective_sha256": sha,
            "partition": "development", "normalization_status": "unchanged",
        }]}))
        self.app.split_manifest = manifest
        checks, _ = self.app.find_similar(self.queue)
        self.assertEqual(self.app.find_similar(self.queue)[0], checks)
        state = self.app.state(checks)
        selected = next(q for q in state["queues"] if q["id"] == checks)
        self.assertEqual(selected["total"], 1)  # Corrected test mail is not a seed.
        item = state["current"]
        self.assertTrue(item["require_body"])
        self.assertNotIn("label", item)
        with self.assertRaisesRegex(ValueError, "body"):
            self.app.decide(checks, 0, "spam", expected_review_id=item["expected_review_id"])
        with self.assertRaisesRegex(ValueError, "Finish"):
            self.app.find_similar(checks)
        self.app.body(checks, 0)
        self.app.decide(checks, 0, "spam", expected_review_id=item["expected_review_id"])
        confirmed_review = self.app.state(checks)["undo_review_id"]
        neighbors, notice = self.app.find_similar(checks)
        self.assertIn("1 candidates", notice)
        self.assertEqual(self.app.find_similar(checks)[0], neighbors)
        state = ReviewApp(self.root).state(neighbors)
        self.assertEqual(state["current"]["subject"], "<script>synthetic 2</script>")
        self.assertNotIn("label", state["current"])
        self.app.decide(neighbors, 0, "ham", "Similar does not mean spam")
        state = self.app.state(neighbors)
        self.assertIsNone(state["current"])
        self.app.undo(neighbors, state["undo_review_id"])
        self.assertIsNotNone(self.app.state(neighbors)["current"])
        self.app.undo(checks, confirmed_review)
        self.assertEqual(self.app.state(checks)["current"]["expected_review_id"],
                         item["expected_review_id"])

    def test_neighbor_seed_changes_elsewhere_are_not_silently_trusted(self):
        for i in range(5):
            self.app.decide(self.queue, i, "spam")
        manifest = self.root / "runs" / "neighbor-split.json"
        manifest.write_text(json.dumps({"records": self.samples}))
        self.app.split_manifest = manifest
        checks, _ = self.app.find_similar(self.queue)
        while (item := self.app.state(checks)["current"]) is not None:
            self.app.body(checks, item["position"])
            self.app.decide(checks, item["position"], "ham",
                            expected_review_id=item["expected_review_id"])
        self.assertEqual(self.app.find_similar(checks)[0], checks)
        store = Store(self.root)
        try:
            store.review("a", self.samples[2]["sha256"], "spam", "Changed elsewhere")
        finally:
            store.close()
        with self.assertRaises(Conflict):
            self.app.find_similar(checks)

    def test_schema_four_migration_backs_up_and_preserves_reviews(self):
        store = Store(self.root)
        store.review("a", self.samples[0]["sha256"], "ham")
        store.db.execute("DROP VIEW active_reviews")
        store.db.execute("DROP TABLE review_retractions")
        store.db.execute("PRAGMA user_version=4")
        store.close()
        migrated = Store(self.root)
        try:
            self.assertEqual(migrated.db.execute("SELECT label FROM active_reviews").fetchone()[0], "ham")
        finally:
            migrated.close()
        backup = self.root / "snapshots" / "pre-review-schema4.sqlite"
        self.assertTrue(backup.is_file())
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        connection = sqlite3.connect(backup)
        try:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 4)
            self.assertEqual(connection.execute("SELECT label FROM reviews").fetchone()[0], "ham")
        finally:
            connection.close()

    def test_http_origin_tokens_assets_and_decisions(self):
        server = create_server(self.app, 0)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_port
        origin = f"http://127.0.0.1:{port}"

        def request(method, path, headers=None, data=None):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                connection.request(method, path, body=data, headers=headers or {})
                response = connection.getresponse()
                return response.status, dict(response.getheaders()), response.read().decode()
            finally:
                connection.close()

        status, headers, html = request("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"])
        self.assertNotIn("Private synthetic", html)
        token = re.search(r'name="hamlet-token" content="([^"]+)"', html)[1]
        auth = {"X-Hamlet-Token": token}
        self.assertEqual(request("POST", "/api/find-similar", data="{}")[0], 403)
        self.assertEqual(request("GET", "/api/state")[0], 403)
        self.assertEqual(request("GET", "/api/state", {**auth, "Host": "attacker.invalid"})[0], 403)
        self.assertEqual(request("GET", "/api/state", {**auth, "Origin": "https://attacker.invalid"})[0], 403)
        self.assertEqual(request("GET", "/api/state", {**auth, "Sec-Fetch-Site": "cross-site"})[0], 403)
        status, _, text = request("GET", "/api/state", auth)
        self.assertEqual(status, 200)
        self.assertIn("<script>synthetic", json.loads(text)["current"]["subject"])
        self.assertNotIn("Private synthetic body", text)
        data = json.dumps({"queue_id": self.queue, "position": 0, "label": "spam"})
        post = {**auth, "Origin": origin, "Content-Type": "application/json"}
        self.assertEqual(request("POST", "/api/decision", post, data)[0], 200)
        self.assertEqual(request("POST", "/api/decision", post, data)[0], 409)
        data = json.dumps({"queue_id": self.queue, "position": 1, "label": "unsure"})
        self.assertEqual(request("POST", "/api/decision", post, data)[0], 200)
        status, _, text = request("POST", "/api/review-unsure", post,
                                  json.dumps({"queue_id": self.queue}))
        self.assertEqual(status, 200)
        state = json.loads(text)
        self.assertEqual(state["unsure_count"], 1)
        self.assertEqual(state["current"]["position"], 0)
        data = json.dumps({"queue_id": state["selected"], **state["current"], "label": "ham"})
        self.assertEqual(request("POST", "/api/decision", post, data)[0], 200)
        self.assertEqual(request("POST", "/api/decision", post, data)[0], 409)
        self.assertEqual(request("POST", "/api/review-unsure", post, "{}")[0], 400)
        self.assertEqual(request("POST", "/api/find-similar", post, "{}")[0], 400)
        self.assertEqual(request("GET", "/../../corpus.sqlite", auth)[0], 404)
        status, headers, diagram = request("GET", "/pipeline.svg")
        self.assertEqual(status, 200)
        self.assertIn("image/svg+xml", headers["Content-Type"])
        self.assertIn("unsafe-inline", headers["Content-Security-Policy"])
        self.assertIn("Better labels before better prompts.", diagram)
        status, _, script = request("GET", "/app.js")
        self.assertEqual(status, 200)
        self.assertNotIn("innerHTML", script)
        self.assertIn("textContent", script)


class ReviewBodyTests(unittest.TestCase):
    def test_html_is_extracted_after_styles_and_never_executed(self):
        raw = ("Content-Type: text/html\r\n\r\n<style>" + "x" * 8000 +
               "</style><script>window.evil=true</script>"
               "<p>Actual message</p><a href='https://example.invalid'>Link</a>").encode()
        body = review_body(raw)
        self.assertIn("Actual message", body["text"])
        self.assertIn("https://example.invalid", body["text"])
        self.assertNotIn("window.evil", body["text"])
        self.assertNotIn("x" * 100, body["text"])

    def test_placeholder_plain_does_not_hide_html_alternative(self):
        raw = (
            b"Content-Type: multipart/alternative; boundary=example\r\n\r\n"
            b"--example\r\nContent-Type: text/plain\r\n\r\n"
            b"An HTML viewer is required to see this message\r\n"
            b"--example\r\nContent-Type: text/html\r\n\r\n"
            b"<p>Actual useful message</p>\r\n--example--\r\n"
        )
        body = review_body(raw)
        self.assertEqual(body["text"], "Actual useful message")
        self.assertIn("HTML viewer", body["alternative"])
        self.assertTrue(body["warnings"])

    def test_plain_body_does_not_hide_html_link_destinations(self):
        raw = (
            b"Content-Type: multipart/alternative; boundary=example\r\n\r\n"
            b"--example\r\nContent-Type: text/plain\r\n\r\n"
            b"Your account notice. Check in online.\r\n"
            b"--example\r\nContent-Type: text/html\r\n\r\n"
            b"<a href='https://trusted.invalid@elsewhere.invalid/ticket?private=token'>"
            b"trusted.invalid</a><a href='https://elsewhere.invalid/other'>Other</a>"
            b"<a href='javascript:alert(1)'>No</a>\r\n--example--\r\n"
        )
        body = review_body(raw)
        self.assertIn("account notice", body["text"])
        self.assertEqual(body["link_hosts"], ["elsewhere.invalid"])
        self.assertNotIn("private", " ".join(body["link_hosts"]))

    def test_link_host_list_is_bounded_and_html_mode_placeholder_is_recognized(self):
        links = "".join(f"<a href='https://host{i}.invalid/path'>Read</a>" for i in range(40))
        raw = (
            "Content-Type: multipart/alternative; boundary=example\r\n\r\n"
            "--example\r\nContent-Type: text/plain\r\n\r\n"
            "This email must be viewed in HTML mode.\r\n"
            "--example\r\nContent-Type: text/html\r\n\r\n"
            "<p>Actual message</p>" + links + "\r\n--example--\r\n"
        ).encode()
        body = review_body(raw)
        self.assertIn("Actual message", body["text"])
        self.assertIn("HTML mode", body["alternative"])
        self.assertEqual(len(body["link_hosts"]), 32)
        self.assertTrue(any("32" in warning for warning in body["warnings"]))

    def test_attachments_are_not_displayed(self):
        raw = (
            b"Content-Type: multipart/mixed; boundary=example\r\n\r\n"
            b"--example\r\nContent-Type: text/plain\r\n\r\nInline text\r\n"
            b"--example\r\nContent-Type: text/plain\r\n"
            b"Content-Disposition: attachment; filename=secret.txt\r\n\r\n"
            b"Do not display this attachment\r\n--example--\r\n"
        )
        body = review_body(raw)
        self.assertEqual(body["text"], "Inline text")
        self.assertNotIn("attachment", body["alternative"])


if __name__ == "__main__":
    unittest.main()

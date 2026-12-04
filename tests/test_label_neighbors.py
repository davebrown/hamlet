import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from hamlet.label_neighbors import discover, main, manifest_records, write_report
from hamlet.store import Store


TEXT = " ".join(f"distinctword{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(90))


class LabelNeighborTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = Store(self.root)
        self.addCleanup(self.store.close)
        self.rows = []
        self.manifest = self.root / "runs" / "split-fixture.json"
        self.seed = self.mail("seed")
        self.store.review("a", self.seed["sha256"], "spam", "Human correction")

    def mail(self, name, *, text=TEXT, sender="Campaign <offers@example.invalid>",
             subject="A specific campaign offer", folder="INBOX", partition="development", account="a"):
        raw = (f"From: {sender}\r\nTo: reader@recipient.invalid\r\n"
               f"Subject: {subject}\r\nMessage-ID: <{name}@example.invalid>\r\n\r\n{text}").encode()
        sha = self.store.add(account, folder, "1", len(self.rows) + 1, "2026-01-01", raw)
        row = {"account": account, "sha256": sha, "effective_sha256": sha,
               "normalization_status": "unchanged", "partition": partition,
               "group_ids": [], "content_identity": sha}
        self.rows.append(row)
        return row

    def find(self, sources=None, **options):
        self.manifest.write_text(json.dumps({"parameters": {}, "records": self.rows}))
        return discover(self.root, self.manifest, "a",
                        sources or [self.seed["sha256"]], **options)

    def test_selects_only_unreviewed_opposite_label_development_and_preserves_corpus(self):
        candidate = self.mail("candidate")
        self.mail("already-correct", folder="spam")
        self.mail("curated", folder="ham-sample")
        reviewed = self.mail("reviewed")
        self.store.review("a", reviewed["sha256"], "ham")
        unsure = self.mail("unsure")
        self.store.review("a", unsure["sha256"], "unsure")
        ambiguous = self.mail("ambiguous")
        self.store.db.execute(
            "INSERT INTO entries SELECT account,'spam',uidvalidity,999,sha256,internal_date,"
            "'spam',label_source,exported_at,raw_internal_date,date_warning "
            "FROM entries WHERE sha256=?", (ambiguous["sha256"],))
        self.store.db.commit()
        self.mail("different-account", account="b")
        unsafe = self.mail("unsafe")
        unsafe["normalization_status"] = "limited"
        holdout = self.mail("holdout", partition="test")
        self.store.message_path(holdout["sha256"]).write_bytes(b"must never be opened")
        before = list(self.store.db.iterdump())
        report = self.find()
        self.assertEqual([r["sha256"] for r in report["records"]], [candidate["sha256"]])
        self.assertEqual(report["records"][0]["tier"], "strong_family")
        self.assertNotIn("label", report["records"][0])
        self.assertEqual(list(self.store.db.iterdump()), before)
        self.assertEqual(self.find(), report)
        path = write_report(self.root, report)
        self.assertEqual(write_report(self.root, report), path)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    def test_latest_active_correction_retraction_and_holdout_seed_protection(self):
        self.mail("candidate")
        holdout = self.mail("held-out-seed", partition="test")
        self.store.review("a", holdout["sha256"], "spam")
        self.store.message_path(holdout["sha256"]).write_bytes(b"unseen holdout")
        with self.assertRaisesRegex(ValueError, "No corrected"):
            self.find([holdout["sha256"]])
        self.store.review("a", self.seed["sha256"], "ham", "Reverted correction")
        with self.assertRaisesRegex(ValueError, "No corrected"):
            self.find()
        review_id = self.store.db.execute("SELECT MAX(id) FROM reviews").fetchone()[0]
        self.store.db.execute("INSERT INTO review_retractions VALUES (?,?,CURRENT_TIMESTAMP)",
                              (review_id, "Undo"))
        self.store.db.commit()
        self.assertEqual(self.find()["selected_count"], 1)

    def test_weak_sender_matches_boilerplate_and_generic_senders_do_not_become_duplicates(self):
        weak = self.mail("weak", subject="Completely unrelated account notice",
                         text="An unrelated personal account confirmation.")
        report = self.find()
        self.assertEqual(report["selected_count"], 0)
        self.assertEqual(report["tiers"], {"exploratory": 1})
        self.assertEqual(self.find(include_weak=True)["records"][0]["sha256"], weak["sha256"])
        boilerplate = ("CLICK BELOW to read this message in your browser. "
                       "To remove your name from this list, follow instructions. " + TEXT)
        seed = self.mail("footer-seed", text=boilerplate)
        self.store.review("a", seed["sha256"], "spam")
        candidate = self.mail("footer-candidate", text=boilerplate)
        report = self.find([seed["sha256"]])
        row = next(r for r in report["records"] if r["sha256"] == candidate["sha256"])
        self.assertEqual(row["tier"], "supported_family")
        self.assertTrue(row["matches"][0]["boilerplate_only"])
        daemon = self.mail("daemon-seed", folder="spam", sender="MAILER-DAEMON@host.invalid",
                           subject="A specific bounce", text=TEXT)
        self.store.review("a", daemon["sha256"], "ham")
        self.mail("daemon-other", folder="spam", sender="MAILER-DAEMON@host.invalid",
                  subject="Totally unrelated", text="Different notification text")
        self.assertEqual(self.find([daemon["sha256"]])["candidate_count"], 0)

    def test_integrity_checks_and_readonly_cli_with_explicit_seed_file(self):
        candidate = self.mail("candidate")
        self.find()
        seed_file = self.root / "seeds.json"
        seed_file.write_text(json.dumps([self.seed["sha256"]]))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["--data-root", str(self.root), "--split-manifest", str(self.manifest),
                                   "--account", "a", "--seed-file", str(seed_file)]), 0)
        self.assertEqual(json.loads(output.getvalue())["selected_count"], 1)
        self.store.message_path(candidate["sha256"]).write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.find()
        with self.assertRaisesRegex(ValueError, "SHA256"):
            self.find([{"not": "an identity"}])
        with self.assertRaisesRegex(ValueError, "private data root"):
            discover(self.root, self.root.parent / "outside.json", "a", [self.seed["sha256"]])

    def test_streams_compact_and_pretty_manifest_records_across_buffer_boundaries(self):
        expected = [{"text": "a" * 70000 + 'unicode \u00e9 ], } "'}, {"partition": "test"}]
        for indent in (None, 2):
            self.manifest.write_text(json.dumps(
                {"excluded_records": [{"not": "a candidate"}], "records": expected}, indent=indent))
            self.assertEqual(list(manifest_records(self.manifest)), expected)
        self.manifest.write_text('{"records":[{"incomplete":')
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            list(manifest_records(self.manifest))

import hashlib
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from hamlet.cli import parser, run
from hamlet.normalization import NormalizedMessage
from hamlet.spamassassin_metadata import (
    MAX_HEADER_BYTES, backfill, extract_metadata, strip_spamassassin_headers,
)
from hamlet.store import Store


RAW = (
    b"From: Sender <sender@example.invalid>\r\nSubject: Receipt\r\n"
    b"X-Spam-Checker-Version: SpamAssassin synthetic\r\n"
    b"X-Spam-Status: No, score=-1.5 required=5.0 tests=DKIM_VALID,\r\n"
    b" SPF_PASS autolearn=ham version=4.0\r\n"
    b"X-Spam-Score: -1.5\r\nX-Spam-Flag: NO\r\n"
    b"X-Spam-Report: first report\r\nX-Spam-Report: second report\r\n"
    b"\r\nBody remains byte-exact.\r\n"
)


class SpamAssassinMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = Store(self.root)
        self.addCleanup(lambda: self.store.close())

    def test_extracts_observations_preserving_duplicate_headers_and_folding(self):
        data = extract_metadata(RAW)
        self.assertEqual((data["verdict"], data["score"], data["required_score"]),
                         ("no", -1.5, 5.0))
        self.assertEqual(data["tests"], ["DKIM_VALID", "SPF_PASS"])
        self.assertEqual(data["checker_versions"], ["SpamAssassin synthetic"])
        reports = [h["value"] for h in data["headers"] if h["name"] == "X-Spam-Report"]
        self.assertEqual(reports, ["first report", "second report"])
        self.assertIn("\r\n ", data["headers"][1]["value"])
        self.assertFalse(data["warnings"])

    def test_conflicting_untrusted_values_are_not_silently_selected(self):
        raw = RAW.replace(b"X-Spam-Score: -1.5", b"X-Spam-Score: 99").replace(
            b"X-Spam-Flag: NO", b"X-Spam-Flag: YES")
        data = extract_metadata(raw)
        self.assertIsNone(data["score"])
        self.assertIsNone(data["verdict"])
        self.assertIn("conflicting_scores", data["warnings"])
        self.assertIn("conflicting_verdicts", data["warnings"])
        self.assertEqual(len(data["headers"]), 6)
        limited = extract_metadata(b"X-Spam-Report: " + b"x" * MAX_HEADER_BYTES)
        self.assertIn("header_size_limit", limited["warnings"])
        self.assertIsNone(extract_metadata(b"X-Spam-Score: nan\n\n")["score"])
        historical = extract_metadata(b"X-Spam-Status: No, hits=-2.5 required=5.0\n\n")
        self.assertEqual(historical["score"], -2.5)
        duplicate = extract_metadata(b"X-Spam-Status: Yes, score=8 score=9 required=5\n\n")
        self.assertIsNone(duplicate["score"])
        self.assertIn("conflicting_scores", duplicate["warnings"])

    def test_store_indexes_original_and_derived_without_relabeling_or_rewriting(self):
        digest = self.store.add("a", "INBOX", "1", 1, "2026-01-01", RAW)
        derived = RAW.replace(b"first report", b"different observation")
        self.store.save_normalized(
            digest, "synthetic", NormalizedMessage(derived, "unwrapped", (), ()))
        self.assertEqual(self.store.message_path(digest).read_bytes(), RAW)
        self.assertEqual(self.store.derived_path(hashlib.sha256(derived).hexdigest()).read_bytes(),
                         derived)
        self.assertEqual(self.store.db.execute(
            "SELECT COUNT(*) FROM spamassassin_metadata").fetchone()[0], 2)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 0)
        self.assertEqual(self.store.db.execute(
            "SELECT provisional_label FROM entries").fetchone()[0], "ham")
        self.store.db.execute("DELETE FROM spamassassin_metadata")
        self.store.db.commit()
        self.assertEqual(backfill(self.store)["indexed"], 2)
        self.assertEqual(backfill(self.store)["already_indexed"], 2)

    def test_schema_five_migration_and_backfill_are_private_resumable_and_integrity_checked(self):
        digest = self.store.add("a", "INBOX", "1", 1, "2026-01-01", RAW)
        self.store.review("a", digest, "ham", "Human decision")
        self.store.db.execute("DROP TABLE spamassassin_metadata")
        self.store.db.execute("PRAGMA user_version=5")
        self.store.close()
        self.store = Store(self.root)
        backup = self.root / "snapshots/pre-metadata-schema5.sqlite"
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)
        result = run(parser({}).parse_args(["corpus", "index-spamassassin"]), self.store)
        self.assertEqual(result["indexed"], 1)
        self.assertEqual(result["artifacts_with_headers"], 1)
        self.assertEqual(backfill(self.store)["already_indexed"], 1)
        self.assertEqual(self.store.message_path(digest).read_bytes(), RAW)
        self.assertEqual(self.store.db.execute("SELECT label FROM reviews").fetchone()[0], "ham")
        self.store.db.execute("DELETE FROM spamassassin_metadata")
        self.store.db.commit()
        self.store.message_path(digest).write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "integrity"):
            backfill(self.store)
        self.assertEqual(self.store.db.execute(
            "SELECT COUNT(*) FROM spamassassin_metadata").fetchone()[0], 0)

    def test_stripping_removes_only_top_level_header_fields_without_serialization(self):
        for separator in (b"\r\n", b"\n"):
            raw = separator.join((
                b"From: sender@example.invalid",
                b"x-SpAm-Status: Yes, score=99 SECRET_HEADER",
                b"\tfolded SECRET_HEADER",
                b"X-SpamAssassin: SECRET_HEADER",
                b"Subject: Unchanged",
                b"", b"X-Spam-Status: BODY_TEXT_NOT_A_HEADER", b"\x00\xff", b"",
            ))
            stripped = strip_spamassassin_headers(raw)
            self.assertNotIn(b"SECRET_HEADER", stripped)
            self.assertEqual(stripped.split(separator + separator, 1)[1],
                             raw.split(separator + separator, 1)[1])
            self.assertIn(b"Subject: Unchanged", stripped)
            self.assertEqual(strip_spamassassin_headers(stripped), stripped)
        raw = b"No headers here\nX-Spam-Status: body text\n"
        self.assertEqual(strip_spamassassin_headers(raw), raw)

    def test_headerless_message_gets_an_index_row_without_invented_verdict(self):
        digest = self.store.add("a", "INBOX", "1", 1, "2026-01-01", b"\nPlain message")
        row = self.store.db.execute(
            "SELECT * FROM spamassassin_metadata WHERE artifact_sha256=?", (digest,)).fetchone()
        self.assertEqual(row["header_count"], 0)
        self.assertEqual(json.loads(row["headers"]), [])
        self.assertIsNone(row["verdict"])


if __name__ == "__main__":
    unittest.main()

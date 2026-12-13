import json
import math
from pathlib import Path
import tempfile
import unittest

from hamlet import sa_baseline
from hamlet.review_ui.app import ReviewApp
from hamlet.spamassassin_metadata import INDEX_VERSION
from hamlet.store import Store


class SABaselineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = Store(self.root)
        self.addCleanup(self.store.close)
        ReviewApp(self.root)  # creates the review queue tables
        self.store.db.execute("INSERT INTO review_ui_queues(id,name,kind,account,parameters) "
                              "VALUES ('q','Random','random','a','{}')")
        self.rows = []

    def mail(self, name, label, folder, score, *, random=True, sol="ham", terra="ham"):
        raw = f"From: x@example.invalid\r\nSubject: {name}\r\n\r\nbody {name}".encode()
        sha = self.store.add("a", folder, "1", len(self.rows) + 1, "2026-01-01", raw)
        self.store.review("a", sha, label)
        if score is not None:
            self.store.db.execute(
                "INSERT OR REPLACE INTO spamassassin_metadata(artifact_sha256,index_version,headers,"
                "header_count,verdict,score,required_score,tests,checker_versions,warnings) "
                "VALUES (?,?,'[]',0,?,?,5,'[]','[]','[]')",
                (sha, INDEX_VERSION, "yes" if score >= 5 else "no", score))
        if random:
            self.store.db.execute(
                "INSERT INTO review_ui_items(queue_id,position,sha256,effective_sha256,"
                "normalization_status) VALUES ('q',?,?,?,'unchanged')", (len(self.rows), sha, sha))
        self.store.db.commit()
        self.rows.append((sha, sol, terra))
        return sha

    def write_runs(self):
        runs = {}
        for index, name in enumerate(("sol", "terra")):
            directory = self.root / "runs" / f"paired-{name}"
            directory.mkdir(parents=True)
            for number, row in enumerate(self.rows):
                for arm in ("baseline", "mismatch"):
                    (directory / f"row-{number:04d}-{arm}.json").write_text(json.dumps(
                        {"arm": arm, "sha256": row[0], "predicted": row[1 + index]}))
            (directory / "report.json").write_text(json.dumps({"arms": {"baseline": {
                "completed": len(self.rows), "cost": {"estimated_cost_usd": 0.002 * len(self.rows)}}}}))
            runs[name] = directory.name
        return runs

    def test_baseline_distinguishes_verdict_from_routing_and_excludes_targeted(self):
        self.mail("sa-fp", "ham", "spam", 7)
        self.mail("routed-by-rule", "spam", "spam", 1)
        self.mail("sa-miss", "spam", "Junk", 2)
        self.mail("clean", "ham", "INBOX", -3)
        self.mail("targeted", "ham", "spam", 9, random=False)
        unsure = self.mail("unsure", "ham", "INBOX", 0)
        self.store.review("a", unsure, "unsure")
        db = sa_baseline.connect(self.root)
        records, excluded = sa_baseline.load(db, "a")
        db.close()
        report = sa_baseline.baseline_report(records)
        self.assertEqual(excluded, 1)
        self.assertEqual(report["messages"], 4)
        self.assertEqual((report["sa_verdict"]["ham_fp"], report["sa_verdict"]["spam_tp"]), (1, 0))
        self.assertEqual((report["sa_routing"]["ham_fp"], report["sa_routing"]["spam_tp"]), (1, 1))
        self.assertEqual(report["score_bands"]["5-10"], {"ham": 1})

    def test_cascade_routes_by_score_band_and_counts_calls(self):
        model = lambda record: record["model"]
        records = [{"score": 12, "model": False}, {"score": 3, "model": True},
                   {"score": -6, "model": True}, {"score": None, "model": True}]
        predict = sa_baseline.cascade(10, -5, model)
        self.assertEqual([predict(r) for r in records], [True, True, False, True])
        self.assertEqual(sa_baseline.calls(records, 10, -5), 2)
        self.assertEqual(sa_baseline.calls(records, math.inf, -math.inf), 4)

    def test_frontier_drops_dominated_policies(self):
        rows = [{"ham_fp": 0, "spam_tp": 9, "monthly_usd": 1},
                {"ham_fp": 1, "spam_tp": 9, "monthly_usd": 2},
                {"ham_fp": 1, "spam_tp": 10, "monthly_usd": 2}]
        self.assertEqual(sa_baseline.frontier(rows), [rows[0], rows[2]])

    def test_run_is_read_only_and_freezes_report(self):
        self.mail("spam-high", "spam", "spam", 15, sol="ham", terra="ham")
        self.mail("spam-mid", "spam", "INBOX", 3, sol="spam", terra="spam")
        self.mail("ham-mid", "ham", "INBOX", 2, sol="spam", terra="ham")
        runs = self.write_runs()
        before = (self.root / "corpus.sqlite").read_bytes()
        path, report = sa_baseline.run(self.root, "a", runs)
        self.assertEqual((self.root / "corpus.sqlite").read_bytes(), before)
        self.assertTrue(path.name.startswith("sa-baseline-"))
        self.assertEqual(json.loads(path.read_text()), report)
        policies = {row["policy"]: row for row in report["cascade"]["policies"]}
        self.assertEqual(policies["sol alone"]["ham_fp"], 1)
        self.assertEqual(policies["both alone"]["ham_fp"], 0)
        high = policies["cascade sol low=-inf high=10"]
        self.assertEqual((high["spam_tp"], high["calls"]), (2, 2))
        self.assertIn("| SA verdict |", sa_baseline.summary(report))


if __name__ == "__main__":
    unittest.main()

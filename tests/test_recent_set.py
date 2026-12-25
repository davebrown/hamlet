import unittest

from hamlet import recent_set as r


class RecentSetTests(unittest.TestCase):
    def test_recipients_reads_own_domain_locals_without_tags(self):
        raw = (b"X-Original-To: me+news@own.example\r\nTo: Me <me@own.example>, x@other.example\r\n"
               b"Cc: Kid <kid@mail.own.example>\r\n\r\nbody")
        self.assertEqual(r.recipients(raw, ("own.example",)), {"me", "kid"})
        self.assertEqual(r.recipients(b"To: a@b.example\r\n\r\n", ("own.example",)), set())

    def test_sa_score(self):
        self.assertEqual(r.sa_score(b"X-Spam-Status: Yes, score=12.3 required=5.0\r\n\r\n"), 12.3)
        self.assertEqual(r.sa_score(b"X-Spam-Status: No, score=-0.1\r\n\r\n"), -0.1)
        self.assertIsNone(r.sa_score(b"Subject: x\r\n\r\n"))

    def test_classify_prefers_human_then_junk_then_high_sa_score(self):
        spam_folder = {"folders": ["spam"], "sa_score": 12.0}
        self.assertEqual(r.classify(spam_folder, {"label": "ham"}), ("ham", "human"))
        self.assertEqual(r.classify(spam_folder, None), ("spam", "spamassassin_10_plus"))
        self.assertEqual(r.classify({"folders": ["spam"], "sa_score": 7.0}, None),
                         (None, "needs_review"))
        self.assertEqual(r.classify({"folders": ["Junk"], "sa_score": None}, None),
                         ("spam", "user_moved_to_junk"))
        self.assertEqual(r.classify({"folders": ["INBOX"], "sa_score": None}, None),
                         (None, "needs_review"))
        self.assertEqual(r.classify({"folders": ["INBOX", "spam"], "sa_score": 15.0},
                                    {"label": "unsure"}), (None, "needs_review"))


if __name__ == "__main__":
    unittest.main()

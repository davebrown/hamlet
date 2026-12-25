from pathlib import Path
import tempfile
import unittest

from hamlet import known_senders as k


class KnownSenderTests(unittest.TestCase):
    def test_org_domain_and_sender_key(self):
        self.assertEqual(k.org_domain("Mail.E.Example.com."), "example.com")
        self.assertEqual(k.org_domain("shop.example.co.uk"), "example.co.uk")
        self.assertEqual(k.org_domain("a.spammer.sa.com"), "spammer.sa.com")
        self.assertEqual(k.org_domain("x.example.co.jp"), "example.co.jp")
        self.assertIsNone(k.org_domain("sa.com"))
        self.assertIsNone(k.org_domain("localhost"))
        self.assertIsNone(k.org_domain("bad_label.com"))
        self.assertEqual(k.sender_key("News@e.Example.com"), "example.com")
        self.assertEqual(k.sender_key("Friend@gmail.com"), "friend@gmail.com")
        self.assertEqual(k.sender_key("friend@cox.net"), "friend@cox.net")
        self.assertEqual(k.sender_key("me@mail.own.example", {"own.example"}), "me@own.example")
        self.assertIsNone(k.sender_key("no-at-sign"))

    def test_sender_fields_reads_from_dkim_and_transaction(self):
        raw = (b"DKIM-Signature: v=1; a=rsa-sha256; d=mail.example.com; s=x\r\n"
               b"From: Shop <orders@example.com>\r\nSubject: Your order has shipped\r\n\r\nbody")
        fields = k.sender_fields(raw)
        self.assertEqual((fields["sender_key"], fields["dkim_aligned"], fields["transactional"]),
                         ("example.com", True, True))
        forged = k.sender_fields(b"From: x@example.com\r\nSubject: Hi\r\n\r\n")
        self.assertFalse(forged["dkim_aligned"] or forged["transactional"])
        self.assertIsNone(k.sender_fields(b"From: a@x.com, b@y.com\r\n\r\n")["sender_key"])

    def test_lookup_uses_only_earlier_mail_and_excludes_itself(self):
        with tempfile.TemporaryDirectory() as directory:
            db = k.connect(Path(directory))
            db.executemany("INSERT INTO sender_events VALUES (?,?,?,?,?,?,?,?)", [
                ("a", "1", "example.com", 1, "2020-01-01T00:00:00+00:00", "ham", "folder", 1),
                ("a", "2", "example.com", 1, "2021-06-01T00:00:00+00:00", "ham", "human", 0),
                ("a", "3", "example.com", 0, "2022-01-01T00:00:00+00:00", "spam", "folder", 0),
                ("a", "4", "example.com", 1, "2023-01-01T00:00:00+00:00", "ham", "folder", 0),
            ])
            history = k.lookup(db, "a", "example.com", "2023-01-01T00:00:00+00:00", "2")
            db.close()
        self.assertEqual((history["ham"], history["spam"], history["transactions"]), (1, 1, 1))
        self.assertEqual(
            k.history_line(history),
            "Sender history for example.com: the recipient kept 1 earlier email (in 2020-01), "
            "including 1 order or receipt email; marked 1 earlier email as spam.")
        history.update(ham=2, transactions=0, last="2021-06-01")
        self.assertEqual(k.history_line(history), "Sender history for example.com: the "
                         "recipient kept 2 earlier emails (2020-01 to 2021-06); marked 1 "
                         "earlier email as spam.")
        none = {"key": "new.example", "ham": 0, "spam": 0, "transactions": 0,
                "first": None, "last": None}
        self.assertEqual(k.history_line(none), "Sender history: none for new.example.")


if __name__ == "__main__":
    unittest.main()

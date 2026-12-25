"""Local sender history: has the recipient kept mail from this sender's domain before?

The classifier gets one short line per email instead of a vendor list. Built only
from development-partition mail, so test and reserved acceptance mail are never
read. Lookups count events strictly before the email's delivery time and never
the email itself, so evaluation cannot see its own label.
"""

import argparse
from collections import Counter
from email import policy
from email.parser import BytesHeaderParser
from email.utils import getaddresses
import json
import os
from pathlib import Path
import re
import sqlite3

import tldextract

from .acceptance import load_reservation, private_path
from .label_neighbors import latest_reviews, manifest_records

VERSION = "known-senders-v2"
DB_NAME = "known-senders.sqlite"
HEADER_BYTES = 65536
# Public suffix list, including its private section (e.g. sa.com, blogspot.com),
# from tldextract's bundled snapshot: no network fetch, so builds are reproducible.
SUFFIXES = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None,
                                 include_psl_private_domains=True)

# Domains shared by unrelated senders: key these by full address instead.
SHARED_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "rocketmail.com",
    "hotmail.com", "outlook.com", "live.com", "msn.com", "aol.com", "icloud.com",
    "me.com", "mac.com", "comcast.net", "verizon.net", "att.net", "sbcglobal.net",
    "earthlink.net", "proton.me", "protonmail.com", "gmx.com", "gmx.net",
    "mail.com", "zoho.com", "fastmail.com", "yandex.com", "qq.com", "163.com",
    "substack.com", "googlegroups.com", "groups.io", "mailchimpapp.com",
    "mailchimp.com", "sendgrid.net", "amazonses.com", "constantcontact.com",
    "surveymonkeyuser.com", "medium.com", "facebookmail.com", "linkedin.com",
    # Internet-provider and regional mailboxes: individuals, not one organization.
    "cox.net", "charter.net", "rr.com", "frontier.com", "frontiernet.net",
    "optonline.net", "optimum.net", "centurylink.net", "q.com", "windstream.net",
    "bellsouth.net", "pacbell.net", "prodigy.net", "embarqmail.com", "mindspring.com",
    "netzero.net", "netzero.com", "juno.com", "netscape.net", "aim.com", "cs.com",
    "wowway.com", "rcn.com", "suddenlink.net", "mediacombb.net", "cableone.net",
    "xfinity.com", "aol.co.uk", "yahoo.co.uk", "yahoo.ca", "yahoo.com.au", "yahoo.fr",
    "yahoo.de", "yahoo.co.jp", "yahoo.co.in", "hotmail.co.uk", "hotmail.fr", "live.co.uk",
    "outlook.co.uk", "btinternet.com", "sky.com", "virginmedia.com", "ntlworld.com",
    "shaw.ca", "rogers.com", "sympatico.ca", "telus.net", "bigpond.com", "optusnet.com.au",
    "web.de", "t-online.de", "orange.fr", "free.fr", "wanadoo.fr", "laposte.net",
    "libero.it", "mail.ru", "rediffmail.com", "tutanota.com", "pm.me", "hey.com",
    "duck.com", "hushmail.com", "inbox.com", "usa.net", "excite.com", "lycos.com",
}
TRANSACTION = re.compile(
    r"\b(?:order (?:confirmation|confirmed|#|number|received|has shipped)|your order|"
    r"receipt|invoice|has shipped|shipping confirmation|payment (?:received|confirmation)|"
    r"thank you for your (?:order|purchase|payment)|booking confirmation|"
    r"reservation confirm|purchase confirmation)\b", re.I)


def org_domain(domain):
    """Organizational domain: mail.e.example.com -> example.com, a.b.sa.com -> b.sa.com."""
    labels = [label for label in (domain or "").strip().strip(".").lower().split(".") if label]
    if len(labels) < 2 or not all(re.fullmatch(r"[a-z0-9-]{1,63}", label) for label in labels):
        return None
    parts = SUFFIXES(".".join(labels))
    if not parts.suffix:  # TLD unknown to the snapshot: last two labels
        return ".".join(labels[-2:])
    if not parts.domain:  # the domain is itself a public suffix
        return None
    return f"{parts.domain}.{parts.suffix}"


def sender_key(address, own_domains=()):
    """Organizational domain, or the full address for shared and own domains."""
    address = (address or "").strip().lower()
    if address.count("@") != 1:
        return None
    local, domain = address.split("@")
    organization = org_domain(domain)
    if not organization or not local:
        return None
    if organization in SHARED_DOMAINS or organization in own_domains:
        return f"{local}@{organization}"
    return organization


def sender_fields(raw, own_domains=()):
    """Sender key, DKIM alignment, transactional subject."""
    headers = BytesHeaderParser(policy=policy.compat32).parsebytes(raw[:HEADER_BYTES])
    addresses = [address for _, address in getaddresses(headers.get_all("From", []))
                 if "@" in address]
    from_domain = org_domain(addresses[0].rsplit("@", 1)[1]) if len(addresses) == 1 else None
    key = sender_key(addresses[0], own_domains) if len(addresses) == 1 else None
    dkim = set()
    for signature in headers.get_all("DKIM-Signature", []):
        match = re.search(r"(?:^|;)\s*d\s*=\s*([^;\s]+)", str(signature))
        if match and org_domain(match.group(1)):
            dkim.add(org_domain(match.group(1)))
    subject = str(headers.get("Subject", ""))
    return {"sender_key": key, "from_domain": from_domain, "dkim_domains": sorted(dkim),
            "dkim_aligned": from_domain in dkim if from_domain else False,
            "transactional": bool(TRANSACTION.search(subject))}


def connect(root):
    path = Path(root) / DB_NAME
    db = sqlite3.connect(path)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='sender_events' AND sql LIKE '%from_domain%'").fetchone():
        db.execute("DROP TABLE sender_events")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS sender_events (
            account TEXT NOT NULL, sha256 TEXT NOT NULL, sender_key TEXT,
            dkim_aligned INTEGER NOT NULL, delivered_at TEXT NOT NULL,
            label TEXT NOT NULL, label_source TEXT NOT NULL,
            transactional INTEGER NOT NULL, PRIMARY KEY(account, sha256));
        CREATE INDEX IF NOT EXISTS sender_events_domain
            ON sender_events(account, sender_key, delivered_at);
        CREATE TABLE IF NOT EXISTS build_info (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """)
    return db


def build(root, account="dave", own_domains=(), recent=None):
    """Rebuild from development mail: one event per source message.

    ``own_domains`` are the recipient's domains, keyed by full address because
    spam often forges them. Kept out of the repository. ``recent`` is an
    optional recent-development manifest directory (#20) whose labeled mail is
    added; it never overlaps the split or reservation.
    """
    own_domains = {org_domain(domain) for domain in own_domains}
    root = Path(root).expanduser().resolve()
    reservation = load_reservation(root)
    split = private_path(root, root / reservation["split_manifest_path"])
    corpus = sqlite3.connect(root / "corpus.sqlite")
    corpus.row_factory = sqlite3.Row
    reviews = latest_reviews(corpus, account)
    entries = {}
    for row in corpus.execute(
            "SELECT sha256, MIN(internal_date) AS delivered, GROUP_CONCAT(DISTINCT provisional_label)"
            " AS labels FROM entries WHERE account=? GROUP BY sha256", (account,)):
        entries[row["sha256"]] = row
    corpus.close()
    reserved = {row["sha256"] for row in reservation["records"]}
    events, counts = [], Counter()
    for row in manifest_records(split):
        if row["account"] != account or row["partition"] != "development":
            continue
        if row["sha256"] in reserved:
            raise ValueError("Reserved mail in development partition")
        entry = entries.get(row["sha256"])
        review = reviews.get(row["sha256"])
        if review and review["label"] in ("ham", "spam"):
            label, source = review["label"], "human"
        elif entry and entry["labels"] in ("ham", "spam"):
            label, source = entry["labels"], "folder"
        else:
            counts["no_label"] += 1
            continue
        status = row.get("normalization_status")
        if status not in ("unchanged", "unwrapped") or entry is None:
            counts["skipped_" + str(status)] += 1
            continue
        path = private_path(root, root / row["effective_path"])
        with open(path, "rb") as handle:
            fields = sender_fields(handle.read(HEADER_BYTES), own_domains)
        events.append((account, row["sha256"], fields["sender_key"], fields["dkim_aligned"],
                       entry["delivered"], label, source, fields["transactional"]))
        counts[label] += 1
    recent_digest = None
    if recent is not None:
        from . import recent_set
        meta = recent_set.load(root, recent)
        if meta["split_manifest_sha256"] != reservation["split_manifest_sha256"]:
            raise ValueError("Recent manifest was built against another split")
        recent_digest = Path(recent).name.removeprefix("recent-dev-")
        for record in recent_set.labeled(meta):
            if record["account"] != account:
                continue
            if record["sha256"] in reserved:
                raise ValueError("Reserved mail in recent manifest")
            effective = record["effective_sha256"]
            path = root / ("messages" if effective == record["sha256"] else "derived") \
                / effective[:2] / f"{effective}.eml"
            with open(private_path(root, path), "rb") as handle:
                fields = sender_fields(handle.read(HEADER_BYTES), own_domains)
            events.append((account, record["sha256"], fields["sender_key"],
                           fields["dkim_aligned"], record["delivered_at"], record["label"],
                           record["label_source"], fields["transactional"]))
            counts["recent_" + record["label"]] += 1
    db = connect(root)
    with db:
        db.execute("DELETE FROM sender_events WHERE account=?", (account,))
        db.executemany("INSERT INTO sender_events VALUES (?,?,?,?,?,?,?,?)", events)
        db.execute("INSERT OR REPLACE INTO build_info VALUES ('version', ?)", (VERSION,))
        db.execute("DELETE FROM build_info WHERE key='recent_manifest'")
        if recent_digest:
            db.execute("INSERT INTO build_info VALUES ('recent_manifest', ?)", (recent_digest,))
        db.execute("INSERT OR REPLACE INTO build_info VALUES ('tldextract', ?)",
                   (tldextract.__version__,))
        db.execute("INSERT OR REPLACE INTO build_info VALUES ('own_domains', ?)",
                   (json.dumps(sorted(own_domains)),))
        db.execute("INSERT OR REPLACE INTO build_info VALUES ('split_manifest_sha256', ?)",
                   (reservation["split_manifest_sha256"],))
    db.close()
    return dict(counts)


def lookup(db, account, key, before, exclude_sha256=None):
    """Earlier kept and spam-marked mail from a sender key, strictly before ``before``."""
    if not key:
        return None
    row = db.execute("""
        SELECT SUM(label='ham') AS ham, SUM(label='spam') AS spam,
               SUM(label='ham' AND transactional) AS transactions,
               MIN(CASE WHEN label='ham' THEN delivered_at END) AS first,
               MAX(CASE WHEN label='ham' THEN delivered_at END) AS last
        FROM sender_events WHERE account=? AND sender_key=? AND delivered_at < ?
          AND sha256 != ?""", (account, key, before, exclude_sha256 or "")).fetchone()
    return {"key": key, "ham": row["ham"] or 0, "spam": row["spam"] or 0,
            "transactions": row["transactions"] or 0, "first": row["first"], "last": row["last"]}


def _plural(count, noun):
    return f"{count} {noun}{'' if count == 1 else 's'}"


def history_line(history):
    """The one trusted line placed before the email JSON.

    In production, call this only when the email passed DMARC for its From
    domain; otherwise the sender is unverified and gets UNVERIFIED_LINE.
    """
    if history is None:
        return "Sender history: the From address is unusable."
    if not history["ham"] and not history["spam"]:
        return f"Sender history: none for {history['key']}."
    parts = []
    if history["ham"]:
        first, last = history["first"][:7], history["last"][:7]
        span = f"in {first}" if first == last else f"{first} to {last}"
        kept = f"kept {_plural(history['ham'], 'earlier email')} ({span})"
        if history["transactions"]:
            kept += f", including {_plural(history['transactions'], 'order or receipt email')}"
        parts.append(kept)
    if history["spam"]:
        parts.append("marked " + _plural(history["spam"], "earlier email") + " as spam")
    return f"Sender history for {history['key']}: the recipient " + "; ".join(parts) + "."


UNVERIFIED_LINE = "Sender history: not shown; the sender could not be verified."


def coverage(root, items, account="dave"):
    """How often ham and spam in an evaluation set would get a known-sender line."""
    root = Path(root).expanduser().resolve()
    db = connect(root)
    result = Counter()
    try:
        for item in items:
            event = db.execute("SELECT * FROM sender_events WHERE account=? AND sha256=?",
                               (account, item["sha256"])).fetchone()
            if event is None:
                result[item["expected"], "not_in_db"] += 1
                continue
            history = lookup(db, account, event["sender_key"], event["delivered_at"],
                             item["sha256"])
            ham, spam = (history["ham"], history["spam"]) if history else (0, 0)
            kind = ("kept_only" if ham and not spam else "spam_only" if spam and not ham
                    else "both" if ham else "none")
            result[item["expected"], kind] += 1
    finally:
        db.close()
    return {f"{label}_{kind}": count for (label, kind), count in sorted(result.items())}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("~/hamlet-data").expanduser())
    commands = parser.add_subparsers(dest="command", required=True)
    building = commands.add_parser("build")
    building.add_argument("--own-domain", action="append", default=[],
                          help="Recipient's own domain; repeatable")
    building.add_argument("--recent", type=Path,
                          help="Recent-development manifest directory to include (#20)")
    cover = commands.add_parser("coverage")
    cover.add_argument("plan_dir", type=Path, help="Frozen prompt-compare plan directory")
    args = parser.parse_args(argv)
    os.umask(0o077)
    if args.command == "build":
        recent = private_path(args.data_root.resolve(), args.recent) if args.recent else None
        print(json.dumps(build(args.data_root, own_domains=args.own_domain, recent=recent),
                         indent=2))
        return 0
    from .prompt_compare import load
    _, items = load(private_path(args.data_root.resolve(), args.plan_dir))
    print(json.dumps(coverage(args.data_root, items), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

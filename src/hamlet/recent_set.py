"""Recent development set (#20): mail exported after the split, never reserved or split.

The chronological split put 2025-26 ham in the test and reserved pools. Mail
exported later belongs to no partition, so it can be used for development. This
freezes which of it is usable and with what label:

- the recipient's own mail only (other household members' mail is excluded);
- safe normalization only, as in the split;
- label: latest human review; else Junk (moved there by the recipient) is spam;
  else spam-folder mail with a SpamAssassin score of 10 or more is spam (no ham
  scored 10+ in the 2,000-email development audit); anything else needs review.

Recipient names and domains are passed on the command line, not stored here.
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

from .acceptance import digest, freeze_json, load_reservation, private_path
from .label_neighbors import latest_reviews, manifest_records
from .normalized import algorithm_identity
from .store import private_directory

VERSION = "recent-dev-v1"
HEADER_BYTES = 65536
SA_SPAM_SCORE = 10.0
RECIPIENT_HEADERS = ("X-Original-To", "Delivered-To", "To", "Cc")


def recipients(raw, own_domains):
    """Local parts (before any +tag) of own-domain recipients."""
    headers = BytesHeaderParser(policy=policy.compat32).parsebytes(raw[:HEADER_BYTES])
    found = set()
    for name in RECIPIENT_HEADERS:
        for _, address in getaddresses([str(v) for v in headers.get_all(name, [])]):
            address = address.lower()
            if address.count("@") == 1:
                local, domain = address.split("@")
                if any(domain == d or domain.endswith("." + d) for d in own_domains):
                    found.add(local.split("+")[0])
    return found


def sa_score(raw):
    headers = BytesHeaderParser(policy=policy.compat32).parsebytes(raw[:HEADER_BYTES])
    match = re.search(r"score=(-?\d+(?:\.\d+)?)", str(headers.get("X-Spam-Status", "")))
    return float(match.group(1)) if match else None


def classify(record, review):
    """(label, label_source) or (None, reason)."""
    if review and review["label"] in ("ham", "spam"):
        return review["label"], "human"
    if record["folders"] == ["Junk"]:
        return "spam", "user_moved_to_junk"
    if record["folders"] == ["spam"] and (record["sa_score"] or 0) >= SA_SPAM_SCORE:
        return "spam", "spamassassin_10_plus"
    return None, "needs_review"


def prepare(root, *, exported_since, own_domains, exclude_recipients=(), account="dave"):
    root = Path(root).expanduser().resolve()
    own_domains = tuple(d.lower() for d in own_domains)
    exclude = {local.lower() for local in exclude_recipients}
    if not own_domains:
        raise ValueError("Give the recipient's own domain")
    reservation = load_reservation(root)
    split_path = private_path(root, root / reservation["split_manifest_path"])
    split = json.loads(split_path.read_bytes())
    partitioned = {row["sha256"] for row in manifest_records(split_path)}
    partitioned |= {row["sha256"] for row in split.get("excluded_records", [])}
    reserved = {row["sha256"] for row in reservation["records"]}
    algorithm = algorithm_identity()
    db = sqlite3.connect(f"file:{root / 'corpus.sqlite'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    reviews = latest_reviews(db, account)
    rows = db.execute("""
        SELECT e.sha256, GROUP_CONCAT(DISTINCT e.folder) AS folders,
               MIN(e.internal_date) AS delivered, MIN(e.exported_at) AS exported,
               n.effective_sha256, n.status
        FROM entries e LEFT JOIN normalized_messages n
          ON n.source_sha256=e.sha256 AND n.algorithm=?
        WHERE e.account=? GROUP BY e.sha256 HAVING MIN(e.exported_at) >= ?
        ORDER BY delivered, e.sha256""", (algorithm, account, exported_since)).fetchall()
    db.close()
    records, counts = [], Counter()
    for row in rows:
        sha = row["sha256"]
        record = {"account": account, "sha256": sha, "effective_sha256": row["effective_sha256"],
                  "normalization_status": row["status"], "folders": sorted(row["folders"].split(",")),
                  "delivered_at": row["delivered"], "partition": "recent-development"}
        if sha in reserved or sha in partitioned:
            raise ValueError("Recent mail overlaps the split or reservation")
        if row["status"] not in ("unchanged", "unwrapped"):
            record["excluded"] = "unsafe_normalization"
        else:
            source = (root / "messages" / sha[:2] / f"{sha}.eml").read_bytes()
            effective = source if row["effective_sha256"] == sha else (
                root / "derived" / row["effective_sha256"][:2]
                / f"{row['effective_sha256']}.eml").read_bytes()
            record["sa_score"] = sa_score(source)
            locals_ = recipients(source, own_domains) | recipients(effective, own_domains)
            if not locals_:
                record["excluded"] = "no_own_domain_recipient"
            elif locals_ & exclude:
                record["excluded"] = "other_recipient"
            else:
                label, source_kind = classify(record, reviews.get(sha))
                if label:
                    record["label"], record["label_source"] = label, source_kind
                else:
                    record["excluded"] = source_kind
        counts[record.get("label") or record["excluded"], record.get("label_source", "")] += 1
        records.append(record)
    meta = {"kind": VERSION, "account": account, "exported_since": exported_since,
            "split_manifest_sha256": reservation["split_manifest_sha256"],
            "normalization_algorithm": algorithm, "sa_spam_score": SA_SPAM_SCORE,
            "own_domain_count": len(own_domains), "excluded_recipient_count": len(exclude),
            "counts": {f"{a}:{b}" if b else a: n for (a, b), n in sorted(counts.items())},
            "records": records}
    directory = root / "runs" / f"recent-dev-{digest(meta)}"
    private_directory(directory)
    freeze_json(directory / "manifest.json", meta)
    return directory, meta


def load(root, directory):
    root = Path(root).expanduser().resolve()
    directory = private_path(root, directory)
    meta = json.loads((directory / "manifest.json").read_bytes())
    if meta.get("kind") != VERSION or directory.name != f"recent-dev-{digest(meta)}":
        raise ValueError("Invalid recent development manifest")
    return meta


def labeled(meta):
    return [r for r in meta["records"] if r.get("label") in ("ham", "spam")]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("~/hamlet-data").expanduser())
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--exported-since", required=True, help="ISO date of the post-split export")
    prep.add_argument("--own-domain", action="append", default=[], required=True)
    prep.add_argument("--exclude-recipient", action="append", default=[],
                      help="Local part of another person's address; repeatable")
    args = parser.parse_args(argv)
    os.umask(0o077)
    directory, meta = prepare(args.data_root, exported_since=args.exported_since,
                              own_domains=args.own_domain,
                              exclude_recipients=args.exclude_recipient)
    print(json.dumps({"manifest": str(directory / "manifest.json"), "counts": meta["counts"]},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

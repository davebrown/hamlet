"""Screen a frozen reviewed-development cohort for offline marketing review."""

import argparse
from collections import Counter
from email import policy
from email.parser import BytesHeaderParser
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata

from .acceptance import (
    assert_not_reserved, digest, freeze_json, load_reservation, private_path,
)
from .label_neighbors import manifest_records
from .paired import load_plan
from .review_ui import viewer


VERSION = "marketing-offer-screen-v1"
POLICY_VERSION = "hamlet-label-policy-v3-vendor-relationship-permission"
CONTEXT_FIELDS = {
    "commercial_offer": ("yes", "no", "unclear"),
    "vendor_relationship": ("yes", "no", "unknown", "not-applicable"),
    "unsubscribed": ("yes", "no", "unknown", "not-applicable"),
}
OFFER = re.compile(
    r"\b(?:sale|clearance|coupon|discount|promo(?:tional)?(?: code)?|"
    r"special offer|exclusive offer|limited.time offer|black friday|cyber monday|"
    r"free shipping|free trial|lowest price|best price|deals?|"
    r"save\s+(?:up to\s+)?[$\u00a3\u20ac]?\d+|\d+\s*%\s*off)\b", re.I)
ACTION = re.compile(
    r"\b(?:shop now|buy now|order now|subscribe now|sign up|"
    r"claim (?:your|this)|redeem|apply now|get started|get approved)\b", re.I)
LIST_TEXT = re.compile(
    r"\b(?:unsubscribe|opt.out|newsletter|marketing (?:email|message)|"
    r"promotional (?:email|message)|advertisement)\b", re.I)


def screening_reasons(raw):
    """Return retrieval signals, never a legitimacy or ham/spam decision."""
    headers = BytesHeaderParser(policy=policy.default).parsebytes(
        re.split(rb"\r?\n\r?\n", raw, maxsplit=1)[0] + b"\n\n")
    subject = unicodedata.normalize("NFKC", str(headers.get("Subject", "")))
    body = viewer.review_body(raw)
    text = unicodedata.normalize("NFKC", body["text"] + "\n" + body["alternative"])
    reasons = []
    if headers.get("List-Unsubscribe") is not None or headers.get("List-Id") is not None:
        reasons.append("mailing-list-header")
    if OFFER.search(subject):
        reasons.append("offer-in-subject")
    if OFFER.search(text):
        reasons.append("offer-in-body")
    if ACTION.search(subject + "\n" + text):
        reasons.append("commercial-call-to-action")
    if LIST_TEXT.search(text):
        reasons.append("list-or-opt-out-text")
    return reasons, body["warnings"]


def validate_context(context):
    if (not isinstance(context, dict) or set(context) != set(CONTEXT_FIELDS)
            or any(not isinstance(context[key], str) or context[key] not in choices
                   for key, choices in CONTEXT_FIELDS.items())):
        raise ValueError("Complete the marketing context questions")
    if context["commercial_offer"] != "no" and any(
            context[key] == "not-applicable" for key in ("vendor_relationship", "unsubscribed")):
        raise ValueError("Use unknown when offer context is unavailable")
    return dict(context)


def _enqueue(root, report, path):
    from .review_ui.app import ReviewApp

    app = ReviewApp(root)
    account = app.account(report["account"])
    report_hash = digest(report)
    with app.connection() as db:
        for queue in db.execute(
                "SELECT id,parameters FROM review_ui_queues WHERE kind='marketing' AND account=?",
                (account,)):
            parameters = json.loads(queue["parameters"])
            if (parameters.get("selection_report_sha256") == report_hash
                    and "rereview_of" not in parameters):
                return queue["id"]
        reviews = {}
        for row in report["records"]:
            previous = app._latest(db, account, row["sha256"])
            if previous is None:
                raise ValueError("Marketing re-review requires an existing human review")
            reviews[row["sha256"]] = previous["id"]
    return app.add_queue(
        "Marketing offers - relationship review", "marketing", account, report["records"],
        {"selection_report": str(path), "selection_report_sha256": report_hash,
         "classification_policy_version": POLICY_VERSION, "review_ids": reviews})


def prepare(root, source_plan, *, account=None, create_queue=False):
    root = Path(root).expanduser().resolve()
    source_plan = private_path(root, source_plan)
    plan_bytes = source_plan.read_bytes()
    plan, inputs = load_plan(root, source_plan)
    accounts = {row["account"] for row in inputs}
    if account is None and len(accounts) == 1:
        account = next(iter(accounts))
    if account not in accounts:
        raise ValueError("Select an account in the frozen development cohort")
    reservation = load_reservation(root)
    identities = {(row["account"], row["sha256"]) for row in inputs if row["account"] == account}
    split = private_path(root, root / reservation["split_manifest_path"])
    sources = []
    for row in manifest_records(split):
        if (row["account"], row["sha256"]) in identities:
            if (row.get("partition") != "development"
                    or row.get("normalization_status") not in ("unchanged", "unwrapped")):
                raise ValueError("Screen only safely normalized development messages")
            sources.append(row)
    if len(sources) != len(identities):
        raise ValueError("Development cohort membership differs")
    assert_not_reserved(root, sources)
    selected, counts, warnings = [], Counter(), Counter()
    for row in sorted(sources, key=lambda value: value["sha256"]):
        sha, effective = row["sha256"], row["effective_sha256"]
        folder = "messages" if sha == effective else "derived"
        path = private_path(root, root / folder / effective[:2] / (effective + ".eml"))
        if path.stat().st_size > viewer.MAX_BYTES:
            raise ValueError("Development message exceeds screening safety limit")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != effective:
            raise ValueError("Development message integrity failure")
        reasons, extraction_warnings = screening_reasons(raw)
        warnings.update(extraction_warnings)
        if reasons:
            counts.update(reasons)
            selected.append({
                **{key: row.get(key) for key in (
                    "account", "sha256", "effective_sha256", "content_identity",
                    "component_id", "group_ids", "normalization_status", "partition")},
                "screening_reasons": reasons,
            })
    offer_signals = {"offer-in-subject", "offer-in-body", "commercial-call-to-action"}
    selected.sort(key=lambda row: (
        not bool(offer_signals.intersection(row["screening_reasons"])),
        -len(row["screening_reasons"]), row["sha256"]))
    if (source_plan.read_bytes() != plan_bytes
            or digest(load_reservation(root)) != digest(reservation)
            or hashlib.sha256(split.read_bytes()).hexdigest() != plan["split_manifest_sha256"]):
        raise ValueError("Frozen cohort or reservation changed during screening")
    report = {
        "kind": VERSION, "account": account, "source_plan": str(source_plan),
        "source_plan_sha256": hashlib.sha256(plan_bytes).hexdigest(),
        "split_manifest_sha256": plan["split_manifest_sha256"],
        "acceptance_reservation_sha256": digest(reservation),
        "implementation_sha256": {
            "screen": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "viewer": hashlib.sha256(Path(viewer.__file__).read_bytes()).hexdigest(),
            "html": hashlib.sha256(Path(viewer.__file__).parent.parent.joinpath(
                "grouping.py").read_bytes()).hexdigest(),
        },
        "screened_messages": len(sources), "selected_messages": len(selected),
        "reason_counts": dict(sorted(counts.items())),
        "extraction_warnings": dict(sorted(warnings.items())), "records": selected,
        "classification_policy_version": POLICY_VERSION,
        "selection_rule": "Any mailing-list header, offer wording, commercial call to action, or list/opt-out text.",
        "order_rule": "Offer/action signals first, then more matching signals, then source SHA256.",
        "limitations": [
            "Broad English-language heuristic screening, not an exhaustive marketing detector.",
            "Newsletters, transactional mail and fraudulent offers may also be selected.",
            "Both inline text alternatives are screened; attachments and remote content are not opened.",
            "Selection is not a ham/spam label, proof of legitimacy, relationship or unsubscribe history.",
            "Nonselected messages are not certified policy-aligned; separate spot-checking remains useful.",
            "This targeted reviewed-development subset cannot estimate population performance.",
        ],
    }
    path = root / "runs" / ("marketing-review-" + digest(report)) / "report.json"
    freeze_json(path, report)
    result = {
        "report_path": str(path), "screened_messages": len(sources),
        "selected_messages": len(selected), "reason_counts": report["reason_counts"],
    }
    if create_queue:
        result["queue_id"] = _enqueue(root, report, path)
    return result


def sample_remaining(root, queue_id, *, limit=100, seed="marketing-remaining-1"):
    """Queue a seeded random sample of a marketing queue's undecided items."""
    from .review_ui.app import ReviewApp

    root = Path(root).expanduser().resolve()
    app = ReviewApp(root)
    with app.connection() as db:
        queue = db.execute("SELECT * FROM review_ui_queues WHERE id=? AND kind='marketing'",
                           (queue_id,)).fetchone()
        if queue is None:
            raise ValueError("Unknown marketing queue")
        parameters = json.loads(queue["parameters"])
        if "rereview_of" in parameters or "sample_of" in parameters:
            raise ValueError("Sample only an original marketing queue")
        report_path = private_path(root, Path(parameters["selection_report"]))
        report = json.loads(report_path.read_text())
        if digest(report) != parameters["selection_report_sha256"]:
            raise ValueError("Marketing selection report changed")
        decided = {row[0] for row in db.execute("""
            SELECT DISTINCT r.sha256 FROM review_ui_decisions d
            JOIN active_reviews r ON r.id=d.review_id WHERE d.queue_id=?""", (queue_id,))}
        remaining = [row for row in report["records"] if row["sha256"] not in decided]
        remaining.sort(key=lambda row: hashlib.sha256(
            f"{seed}:{row['sha256']}".encode()).digest())
        chosen = remaining[:limit]
        reviews = {}
        for row in chosen:
            previous = app._latest(db, queue["account"], row["sha256"])
            if previous is None:
                raise ValueError("Marketing re-review requires an existing human review")
            reviews[row["sha256"]] = previous["id"]
    queue = app.add_queue(
        f"Marketing offers - random {len(chosen)} of remaining {len(remaining)}", "marketing",
        queue["account"], chosen,
        {**parameters, "review_ids": reviews, "sample_of": queue_id, "seed": seed,
         "limit": limit, "remaining_population": len(remaining)})
    return {"queue_id": queue, "remaining": len(remaining), "sampled": len(chosen)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("~/hamlet-data").expanduser())
    parser.add_argument("--source-plan", type=Path)
    parser.add_argument("--sample-remaining", metavar="QUEUE_ID",
                        help="queue a seeded random sample of this queue's undecided items")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--account")
    parser.add_argument("--create-queue", action="store_true")
    args = parser.parse_args(argv)
    os.umask(0o077)
    if bool(args.source_plan) == bool(args.sample_remaining):
        parser.error("give exactly one of --source-plan or --sample-remaining")
    try:
        if args.sample_remaining:
            print(json.dumps(sample_remaining(args.data_root, args.sample_remaining,
                                              limit=args.limit), indent=2))
            return 0
        print(json.dumps(prepare(args.data_root, args.source_plan, account=args.account,
                                 create_queue=args.create_queue), indent=2))
        return 0
    except (ValueError, KeyError, OSError, sqlite3.Error):
        parser.exit(1, "Marketing screening failed. Check frozen development inputs and reservation.\n")


if __name__ == "__main__":
    raise SystemExit(main())

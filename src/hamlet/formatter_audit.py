"""Offline structural and transfer-size audit of frozen development inputs."""

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from . import experimental_inputs, prompts, providers
from .acceptance import digest, freeze_bytes, freeze_json, load_reservation, private_path
from .grouping import MAX_RAW_BYTES
from .paired import load_plan


VERSION = "formatter-development-audit-v1"
DEFAULT_MODELS = ("gpt-6.1-terra", "gpt-6.2-sol")


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def payload_size(model, system, user):
    spec = providers.MODEL_SPECS[model]
    data = {"model": model, **deepcopy(spec["settings"])}
    if spec["provider"] == "openai":
        data.update(instructions=system, input=[{"role": "user", "content": user}])
    else:
        data.update(system=system, messages=[{"role": "user", "content": user}])
    return len(json.dumps(data, ensure_ascii=False).encode("utf-8"))


def compare_inputs(legacy, candidate, max_chars):
    before, after = json.loads(legacy), json.loads(candidate)
    old, new = before["body"], after["body"]
    placeholder = (
        old.strip().lower().rstrip(".")
        in experimental_inputs.PLACEHOLDERS - prompts._PLAIN_PLACEHOLDERS)
    if old == new:
        body_change = "unchanged"
    elif placeholder and new.strip():
        body_change = "placeholder-replaced"
    elif old.startswith(new):
        body_change = "shortened-prefix"
    elif new.startswith(old):
        body_change = "expanded-prefix"
    elif " ".join(old.split()) == " ".join(new.split()):
        body_change = "whitespace-only"
    else:
        body_change = "nonprefix-change"
    avoidable = 0
    if body_change == "shortened-prefix":
        low, high = len(new), len(old)
        while low < high:
            middle = (low + high + 1) // 2
            if len(_encoded({**after, "body": old[:middle]})) <= max_chars:
                low = middle
            else:
                high = middle - 1
        avoidable = low - len(new)
    return {
        "changed": legacy != candidate, "body_change": body_change,
        "legacy_body_chars": len(old), "candidate_body_chars": len(new),
        "body_chars_removed": max(0, len(old) - len(new)),
        "avoidable_body_chars_removed": avoidable,
        "nonempty_body_removed": bool(old.strip()) and not bool(new.strip()),
        "headers_unchanged": before["headers"] == after["headers"],
        "html_link_entries": len(after.get("html_links", [])),
        "truncated_url_entries": sum(r.get("url_truncated") is True
                                     for r in after.get("html_links", [])),
        "legacy_input_chars": len(legacy), "candidate_input_chars": len(candidate),
    }


def audit(root, source_plan, label_snapshot, *, models=DEFAULT_MODELS):
    root = Path(root).expanduser().resolve()
    source_plan = private_path(root, source_plan)
    label_snapshot = private_path(root, label_snapshot)
    if (not models or len(set(models)) != len(models)
            or any(model not in providers.MODEL_SPECS for model in models)):
        raise ValueError("Select distinct supported models")
    plan_bytes = source_plan.read_bytes()
    plan, rows = load_plan(root, source_plan)
    snapshot_bytes = label_snapshot.read_bytes()
    snapshot = json.loads(snapshot_bytes)
    if snapshot.get("kind") != "human-label-audit":
        raise ValueError("A frozen human-label snapshot is required")
    labels = {}
    for row in snapshot["records"]:
        key = row["account"], row["sha256"]
        if key in labels or row["label"] not in ("ham", "spam"):
            raise ValueError("Label snapshot must have unique resolved reviews")
        labels[key] = row
    if any((row["account"], row["sha256"]) not in labels for row in rows):
        raise ValueError("Every development source needs a frozen human label")
    reservation_hash = digest(load_reservation(root))
    max_chars = plan["max_chars"]
    system = plan["arms"]["baseline"]["system"]
    details, inputs = [], []
    counts, body_changes, labels_count = Counter(), Counter(), Counter()
    cohorts = defaultdict(Counter)
    payloads = {model: Counter() for model in models}
    fingerprints = {arm: hashlib.sha256() for arm in ("legacy", "candidate")}
    for row in rows:
        sha, effective = row["sha256"], row["effective_sha256"]
        folder = "messages" if sha == effective else "derived"
        path = private_path(root, root / folder / effective[:2] / (effective + ".eml"))
        if path.stat().st_size > MAX_RAW_BYTES:
            raise ValueError("Development archive exceeds extraction bound")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != effective:
            raise ValueError("Development archive integrity failure")
        legacy = prompts.render_email(raw, max_chars, include_reply_to=True)
        if legacy != row["user"]:
            raise ValueError("Legacy input no longer matches the frozen experiment")
        candidate = experimental_inputs.render_email(raw, max_chars, include_reply_to=True)
        if len(candidate) > max_chars:
            raise ValueError("Candidate exceeds the frozen input budget")
        comparison = compare_inputs(legacy, candidate, max_chars)
        review = labels[row["account"], sha]
        labels_count[review["label"]] += 1
        body_changes[comparison["body_change"]] += 1
        for key in ("changed", "nonempty_body_removed", "html_link_entries",
                    "truncated_url_entries", "body_chars_removed", "avoidable_body_chars_removed"):
            counts[key] += comparison[key]
        counts["with_html_links"] += bool(comparison["html_link_entries"])
        counts["headers_changed"] += not comparison["headers_unchanged"]
        counts["with_avoidable_body_loss"] += comparison["avoidable_body_chars_removed"] > 0
        cohorts[row["cohort"]]["messages"] += 1
        cohorts[row["cohort"]]["changed"] += comparison["changed"]
        current_hash = hashlib.sha256(candidate.encode()).hexdigest()
        for arm, user in (("legacy", legacy), ("candidate", candidate)):
            fingerprints[arm].update(json.dumps(
                [sha, effective, hashlib.sha256(user.encode()).hexdigest()],
                separators=(",", ":")).encode() + b"\n")
            for model in models:
                payloads[model][arm] += payload_size(model, system, user)
        details.append({
            "index": row["index"], "account": row["account"], "sha256": sha,
            "cohort": row["cohort"], "frozen_label": review["label"],
            "review_id": review["id"], **comparison,
        })
        inputs.append({
            "index": row["index"], "account": row["account"], "sha256": sha,
            "effective_sha256": effective, "component_id": row["component_id"],
            "expected": review["label"], "review_id": review["id"], "cohort": row["cohort"],
            "input_sha256": current_hash, "user": candidate,
        })
    if fingerprints["legacy"].hexdigest() != plan["input_fingerprint_sha256"]:
        raise ValueError("Reproduced legacy fingerprint differs")
    if (source_plan.read_bytes() != plan_bytes or label_snapshot.read_bytes() != snapshot_bytes
            or digest(load_reservation(root)) != reservation_hash):
        raise ValueError("Frozen inputs, labels or reservation changed during the audit")
    payload = b"".join((json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n").encode()
                       for row in inputs)
    report = {
        "kind": VERSION, "status": "offline-audited-not-run",
        "source_plan_sha256": digest(plan),
        "label_snapshot_sha256": hashlib.sha256(snapshot_bytes).hexdigest(),
        "label_policy_version": snapshot.get("classification_policy_version"),
        "acceptance_reservation_sha256": reservation_hash,
        "candidate_extraction_version": experimental_inputs.EXTRACTION_VERSION,
        "implementation_sha256": {
            "audit": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "renderer": hashlib.sha256(Path(experimental_inputs.__file__).read_bytes()).hexdigest(),
            "providers": hashlib.sha256(Path(providers.__file__).read_bytes()).hexdigest(),
        },
        "max_chars": max_chars, "include_reply_to": True,
        "system_sha256": hashlib.sha256(system.encode()).hexdigest(),
        "messages": len(rows), "frozen_labels": dict(labels_count),
        "summary": dict(counts), "body_changes": dict(body_changes),
        "cohorts": {name: dict(value) for name, value in sorted(cohorts.items())},
        "input_fingerprints": {arm: value.hexdigest() for arm, value in fingerprints.items()},
        "candidate_inputs_file": "inputs.jsonl",
        "candidate_inputs_sha256": hashlib.sha256(payload).hexdigest(),
        "payload_bytes": {
            model: {**dict(totals), "paired_total": sum(totals.values()),
                    "paired_requests": len(rows) * 2,
                    "model_spec_sha256": digest(providers.MODEL_SPECS[model])}
            for model, totals in payloads.items()},
        "records": details, "model_calls": 0, "api_fees_usd": 0,
        "acceptance_email_reads": 0,
        "limitations": [
            "Structural audit only, not a classification or recall experiment.",
            "Frozen historical labels are not certified against a later classification policy.",
            "Exact JSON upload counts use the frozen historical baseline system prompt and current model settings; future prompt/settings changes require remeasurement.",
            "HTTP headers, TLS/TCP, responses and retries are not included.",
            "Prepared inputs do not authorize a model run or acceptance-pool access.",
        ],
    }
    audit_id = digest(report)
    directory = root / "runs" / ("formatter-audit-" + audit_id)
    freeze_bytes(directory / "inputs.jsonl", payload)
    freeze_json(directory / "report.json", report)
    return {
        "audit_id": audit_id, "report_path": str(directory / "report.json"),
        "messages": len(rows), "frozen_labels": report["frozen_labels"],
        "summary": report["summary"], "body_changes": report["body_changes"],
        "payload_bytes": report["payload_bytes"], "model_calls": 0,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("~/hamlet-data").expanduser())
    parser.add_argument("--source-plan", type=Path, required=True)
    parser.add_argument("--label-snapshot", type=Path, required=True)
    parser.add_argument("--models", nargs="+", choices=providers.MODEL_SPECS, default=DEFAULT_MODELS)
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        result = audit(args.data_root, args.source_plan, args.label_snapshot, models=args.models)
    except (ValueError, KeyError, OSError, sqlite3.Error):
        parser.exit(1, "Offline audit failed. Check frozen plans, labels, reservation and archives.\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    raise SystemExit(main())

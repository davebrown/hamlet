"""Paid paired comparison of two prompts on reviewed development mail.

The base arm is spam-v1 unless another is chosen; the variant is a spam-v2
prompt. Both arms send the same frozen 4,000-character inputs from a
domain-mismatch plan's baseline arm; only the system prompt and output format
differ, plus, for history prompts (spam-v2.2), the known-sender line frozen at
preparation and placed before the email JSON. Labels are the latest human
reviews at preparation, so policy-v3 re-reviews are included.
"""

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path

from . import known_senders, paired, prompt_v2, prompts, providers
from .acceptance import digest, freeze_bytes, freeze_json, load_reservation, private_path
from .cap_sweep import run_requests
from .config import read_environment
from .evaluation import upper_binomial
from .hosted import summarize_hosted
from .label_neighbors import latest_reviews
from .store import Store, private_directory

VERSION = "prompt-compare-v1"
BASE = "spam-v1"
VARIANTS = tuple(prompt_v2.PROMPTS)


def arms(plan):
    """Baseline first; plans before v2.1 stored no order and always used spam-v2."""
    return tuple(plan.get("arm_order", (BASE, "spam-v2")))


def output(arm):
    return "label" if arm == BASE else "label_score"


def arm_output(plan, arm):
    return plan["arms"][arm].get("output") or output(arm)


def arm_config(arm):
    if arm == BASE:
        return {"prompt_version": prompts.PROMPT_VERSION,
                "system": prompts.SPAM_SYSTEM_PROMPT, "output": "label"}
    config = {"prompt_version": arm, "policy_version": prompt_v2.SPAM_V2_POLICY,
              "system": prompt_v2.PROMPTS[arm], "output": "label_score"}
    if arm in prompt_v2.HISTORY_PROMPTS:
        config["history"] = known_senders.VERSION
    return config


def user_text(plan, arm, item):
    """The user message: the email JSON, after the history line for history prompts."""
    if plan["arms"][arm].get("history"):
        return item["history_line"] + "\n\n" + item["user"]
    return item["user"]


def history_lines(root, items, account="dave"):
    """Frozen history line per item, from the development-only known-sender DB."""
    reservation = load_reservation(root)
    db = known_senders.connect(root)
    try:
        info = {row["key"]: row["value"] for row in db.execute("SELECT * FROM build_info")}
        if (info.get("version") != known_senders.VERSION
                or info.get("split_manifest_sha256") != reservation["split_manifest_sha256"]):
            raise ValueError("Rebuild the known-sender database")
        for item in items:
            event = db.execute("SELECT * FROM sender_events WHERE account=? AND sha256=?",
                               (account, item["sha256"])).fetchone()
            if event is None:
                raise ValueError("Evaluation email missing from the known-sender database")
            item["history_line"] = known_senders.history_line(known_senders.lookup(
                db, account, event["sender_key"], event["delivered_at"], item["sha256"]))
    finally:
        db.close()
    return info
MODELS = paired.MODELS
THRESHOLDS = (10, 20, 30, 40, 50, 60, 70, 80, 90, 95)


def prepare(root, source_plan, variant="spam-v2", base=BASE):
    if variant not in VARIANTS or base not in (BASE, *VARIANTS) or base == variant:
        raise ValueError("Unknown or repeated prompt")
    root = Path(root).expanduser().resolve()
    source, rows = paired.load_plan(root, source_plan)
    if source["max_chars"] != 4000:
        raise ValueError("Expected the 4,000-character input cap")
    store = Store(root)
    try:
        labels = {sha: row["label"] for sha, row in latest_reviews(store.db, "dave").items()}
    finally:
        store.close()
    items = []
    for row in rows:
        label = labels.get(row["sha256"])
        if label not in ("ham", "spam"):
            continue
        items.append({"index": len(items), "source_plan_index": row["index"],
                      "account": row["account"], "sha256": row["sha256"],
                      "effective_sha256": row["effective_sha256"], "cohort": row["cohort"],
                      "expected": label, "user": row["user"],
                      "input_sha256": row["input_sha256"]})
    configs = {arm: arm_config(arm) for arm in (base, variant)}
    history = None
    if any(config.get("history") for config in configs.values()):
        history = history_lines(root, items)
    data = "".join(json.dumps(item, sort_keys=True) + "\n" for item in items).encode()
    meta = {
        "kind": VERSION, "source_plan_sha256": digest(source), "max_chars": 4000,
        "arms": configs,
        "arm_order": [base, variant],
        "extraction_version": source["extraction_version"],
        "input_version": source["input_version"],
        "inputs_sha256": hashlib.sha256(data).hexdigest(), "messages": len(items),
        "labels": dict(Counter(item["expected"] for item in items)),
        "label_basis": "Latest active human review at preparation.",
    }
    if history is not None:
        meta["known_senders"] = history
    directory = root / "runs" / f"prompt-compare-{digest(meta)}"
    private_directory(directory)
    freeze_bytes(directory / "inputs.jsonl", data)
    freeze_json(directory / "plan.json", meta)
    return directory


def load(directory):
    directory = Path(directory)
    plan = json.loads((directory / "plan.json").read_bytes())
    data = (directory / "inputs.jsonl").read_bytes()
    if (plan.get("kind") != VERSION or directory.name != f"prompt-compare-{digest(plan)}"
            or hashlib.sha256(data).hexdigest() != plan["inputs_sha256"]):
        raise ValueError("Invalid frozen prompt-compare plan")
    items = [json.loads(line) for line in data.decode().splitlines()]
    if len(items) != plan["messages"]:
        raise ValueError("Prompt-compare inputs differ")
    return plan, items


def schedule(plan, items):
    """Alternate which prompt goes first, per message."""
    order = arms(plan)
    requests = []
    for item in items:
        for arm in (order if item["index"] % 2 == 0 else order[::-1]):
            request = {
                "index": len(requests), "source_index": item["index"], "arm": arm,
                "label": item["expected"],
                **{k: item[k] for k in ("sha256", "effective_sha256", "cohort", "expected",
                                        "user", "input_sha256")}}
            if plan["arms"][arm].get("history"):
                request["user"] = user_text(plan, arm, item)
                request["input_sha256"] = hashlib.sha256(request["user"].encode()).hexdigest()
            requests.append(request)
    return requests


def operating_points(records, variant):
    """Ham false positives and spam caught when spam means score >= threshold."""
    scored = [r for r in records if r["arm"] == variant and r.get("score") is not None]
    ham = [r["score"] for r in scored if r["expected"] == "ham"]
    spam = [r["score"] for r in scored if r["expected"] == "spam"]
    points = []
    for threshold in THRESHOLDS:
        fp = sum(score >= threshold for score in ham)
        caught = sum(score >= threshold for score in spam)
        points.append({"threshold": threshold, "ham_fp": fp, "ham": len(ham),
                       "ham_fpr_upper_95": upper_binomial(fp, len(ham)) if ham else None,
                       "spam_caught": caught, "spam": len(spam),
                       "spam_recall": caught / len(spam) if spam else None})
    return points


def summarize(plan, records, elapsed, attempts, total):
    report = summarize_hosted(records, elapsed, attempts)
    report["total"] = total
    report["arms"] = {}
    order = arms(plan)
    base, variant = order
    for arm in order:
        selected = [row for row in records if row["arm"] == arm]
        summary = summarize_hosted(selected, sum(r["wall_seconds"] for r in selected),
                                   [a for a in attempts if a["request"].get("arm") == arm])
        summary["total"] = total // len(order)
        report["arms"][arm] = summary
    pairs = {}
    for row in records:
        pairs.setdefault(row["source_index"], {})[row["arm"]] = row
    count = Counter()
    for pair in pairs.values():
        if len(pair) == 2:
            a, b = pair[base]["predicted"], pair[variant]["predicted"]
            expected = pair[base]["expected"]
            count["paired"] += 1
            count["changed"] += a != b
            count["fixed"] += a != expected and b == expected
            count["broken"] += a == expected and b != expected
            count[f"{expected}_fixed"] += a != expected and b == expected
            count[f"{expected}_broken"] += a == expected and b != expected
    report["base"] = base
    report["changes_vs_base"] = dict(count)
    report["operating_points"] = operating_points(records, variant)
    if arm_output(plan, base) == "label_score":
        report["base_operating_points"] = operating_points(records, base)
    return report


def evaluate(directory, root, model, *, environment, max_cost_usd):
    if model not in MODELS or not math.isfinite(max_cost_usd) or max_cost_usd <= 0:
        raise ValueError("Select Terra or Sol and a positive cost ceiling")
    root = Path(root).expanduser().resolve()
    directory = private_path(root, directory)
    plan, items = load(directory)
    for arm in arms(plan):
        current = prompts.SPAM_SYSTEM_PROMPT if arm == BASE else prompt_v2.PROMPTS.get(arm)
        if plan["arms"][arm]["system"] != current:
            raise ValueError(f"{arm} prompt changed since preparation")
    return run_requests(directory, plan, schedule(plan, items), model, VERSION, __file__,
                        lambda arm: plan["arms"][arm]["system"],
                        lambda arm: arm_output(plan, arm),
                        lambda records, elapsed, attempts, total:
                            summarize(plan, records, elapsed, attempts, total),
                        environment=environment, max_cost_usd=max_cost_usd)


def estimate(plan, items, model):
    """Rough token estimate; not a quote."""
    spec = providers.MODEL_SPECS[model]
    requests = len(items) * len(arms(plan))
    incoming = sum((len(user_text(plan, arm, item).encode())
                    + len(plan["arms"][arm]["system"].encode())) / 4
                   + 16 for item in items for arm in arms(plan))
    return {"requests": requests, "estimated_cost_usd": round(
        (incoming * spec["prices"]["input"] + requests * 12 * spec["prices"]["output"]) / 1e6, 2),
        "basis": "UTF-8 bytes/4 input tokens, twelve output tokens; excludes reasoning."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("~/hamlet-data").expanduser())
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("source_plan", type=Path, help="Frozen domain-mismatch plan.json")
    prep.add_argument("--variant", choices=VARIANTS, default="spam-v2")
    prep.add_argument("--base", choices=(BASE, *VARIANTS), default=BASE)
    run = commands.add_parser("run")
    run.add_argument("plan_dir", type=Path)
    run.add_argument("--model", required=True, choices=MODELS)
    run.add_argument("--max-cost-usd", type=float, default=10)
    run.add_argument("--execute", action="store_true", help="Authorize paid model requests.")
    args = parser.parse_args(argv)
    os.umask(0o077)
    if args.command == "prepare":
        directory = prepare(args.data_root, args.source_plan, args.variant, args.base)
        plan, items = load(directory)
        print(json.dumps({"plan_dir": str(directory), "messages": plan["messages"],
                          "labels": plan["labels"],
                          "estimates": {m: estimate(plan, items, m) for m in MODELS}}, indent=2))
        return 0
    if not args.execute:
        plan, items = load(private_path(args.data_root.resolve(), args.plan_dir))
        print(json.dumps(estimate(plan, items, args.model), indent=2))
        return 0
    report = evaluate(args.plan_dir, args.data_root, args.model,
                      environment=read_environment(), max_cost_usd=args.max_cost_usd)
    summary = {k: report.get(k) for k in ("run_id", "status", "blocked_reason", "completed", "total")}
    summary["cost_usd"] = report["cost"]["estimated_cost_usd"]
    summary["arms"] = {arm: {"ham_fp": s["confusion"].get("ham_as_spam", 0),
                             "spam_caught": s["confusion"].get("spam_as_spam", 0),
                             "invalid": s["invalid_or_failed"]}
                       for arm, s in report["arms"].items()}
    summary["changes"] = report["changes_vs_base"]
    print(json.dumps(summary, indent=2))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

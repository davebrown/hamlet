"""Paid paired comparison of classifier input caps on reviewed development mail.

Only messages whose rendered input changes above 4,000 characters are sent;
unchanged messages would repeat identical requests. Prompt, extraction and model
settings stay fixed; only ``max_chars`` varies.
"""

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import time
from uuid import uuid4

from . import paired, prompts, providers
from .acceptance import digest, freeze_bytes, freeze_json, private_path
from .config import read_environment
from .hosted import (
    _atomic, _failure, _hash_file, _lock, _now, _quality_failure, _read_attempts,
    _read_prefix, _record_attempt, _safe_result, _sync_directory, summarize_hosted,
)
from .label_neighbors import latest_reviews
from .store import Store, private_directory

VERSION = "cap-sweep-v1"
CAPS = (4000, 16000, 32000)
MODELS = paired.MODELS


def effective_path(root, sha256, effective_sha256):
    root = Path(root)
    if sha256 == effective_sha256:
        return root / "messages" / sha256[:2] / f"{sha256}.eml"
    return root / "derived" / effective_sha256[:2] / f"{effective_sha256}.eml"


def build_items(rows, labels, read, caps=CAPS):
    """Keep sources whose input differs at any larger cap; labels are latest human reviews."""
    items = []
    for row in rows:
        label = labels.get(row["sha256"])
        if label not in ("ham", "spam"):
            continue
        raw = read(row)
        inputs = {str(cap): prompts.render_email(raw, cap, include_reply_to=True) for cap in caps}
        if len(set(inputs.values())) == 1:
            continue
        items.append({"index": len(items), "account": row["account"], "sha256": row["sha256"],
                      "effective_sha256": row["effective_sha256"], "cohort": row["cohort"],
                      "expected": label, "inputs": inputs})
    return items


def prepare(root, source_plan):
    root = Path(root).expanduser().resolve()
    plan, rows = paired.load_plan(root, source_plan)
    store = Store(root)
    try:
        labels = {sha: row["label"] for sha, row in latest_reviews(store.db, "dave").items()}
    finally:
        store.close()
    items = build_items(rows, labels,
                        lambda row: effective_path(root, row["sha256"], row["effective_sha256"])
                        .read_bytes())
    data = "".join(json.dumps(item, sort_keys=True) + "\n" for item in items).encode()
    meta = {
        "kind": VERSION, "source_plan_sha256": digest(plan), "caps": list(CAPS),
        "prompt_version": prompts.PROMPT_VERSION, "system": prompts.SPAM_SYSTEM_PROMPT,
        "extraction_version": prompts.EXTRACTION_VERSION,
        "input_version": prompts.REPLY_TO_INPUT_VERSION,
        "renderer_sha256": _hash_file(prompts.__file__),
        "inputs_sha256": hashlib.sha256(data).hexdigest(), "messages": len(items),
        "labels": dict(Counter(item["expected"] for item in items)),
        "label_basis": "Latest active human review at preparation.",
    }
    directory = root / "runs" / f"cap-sweep-{digest(meta)}"
    private_directory(directory)
    freeze_bytes(directory / "inputs.jsonl", data)
    freeze_json(directory / "plan.json", meta)
    return directory


def load(directory):
    directory = Path(directory)
    plan = json.loads((directory / "plan.json").read_bytes())
    data = (directory / "inputs.jsonl").read_bytes()
    if (plan.get("kind") != VERSION or directory.name != f"cap-sweep-{digest(plan)}"
            or hashlib.sha256(data).hexdigest() != plan["inputs_sha256"]):
        raise ValueError("Invalid frozen cap-sweep plan")
    items = [json.loads(line) for line in data.decode().splitlines()]
    if len(items) != plan["messages"]:
        raise ValueError("Cap-sweep inputs differ")
    return plan, items


def schedule(plan, items):
    """Rotate cap order per message so no cap is always first."""
    caps = [str(cap) for cap in plan["caps"]]
    requests = []
    for item in items:
        shift = item["index"] % len(caps)
        for cap in caps[shift:] + caps[:shift]:
            user = item["inputs"][cap]
            requests.append({
                "index": len(requests), "source_index": item["index"], "arm": cap,
                "sha256": item["sha256"], "effective_sha256": item["effective_sha256"],
                "cohort": item["cohort"], "expected": item["expected"], "label": item["expected"],
                "user": user, "input_sha256": hashlib.sha256(user.encode()).hexdigest()})
    return requests


def summarize(plan, records, elapsed, attempts, total):
    report = summarize_hosted(records, elapsed, attempts)
    report["total"] = total
    report["arms"] = {}
    for cap in map(str, plan["caps"]):
        selected = [row for row in records if row["arm"] == cap]
        summary = summarize_hosted(selected, sum(r["wall_seconds"] for r in selected),
                                   [a for a in attempts if a["request"].get("arm") == cap])
        summary["total"] = total // len(plan["caps"])
        report["arms"][cap] = summary
    by_source = {}
    for row in records:
        by_source.setdefault(row["source_index"], {})[row["arm"]] = row
    base = str(plan["caps"][0])
    report["changes_vs_" + base] = {}
    for cap in map(str, plan["caps"][1:]):
        count = Counter()
        for pair in by_source.values():
            if base in pair and cap in pair:
                a, b, expected = pair[base]["predicted"], pair[cap]["predicted"], pair[base]["expected"]
                count["paired"] += 1
                count["changed"] += a != b
                count["fixed"] += a != expected and b == expected
                count["broken"] += a == expected and b != expected
                count[f"{expected}_changed"] += a != b
        report["changes_vs_" + base][cap] = dict(count)
    return report


def evaluate(directory, root, model, *, environment, max_cost_usd):
    if model not in MODELS or not math.isfinite(max_cost_usd) or max_cost_usd <= 0:
        raise ValueError("Select Terra or Sol and a positive cost ceiling")
    root = Path(root).expanduser().resolve()
    directory = private_path(root, directory)
    plan, items = load(directory)
    return run_requests(directory, plan, schedule(plan, items), model, VERSION, __file__,
                        lambda arm: plan["system"], lambda arm: "label",
                        lambda records, elapsed, attempts, total:
                            summarize(plan, records, elapsed, attempts, total),
                        environment=environment, max_cost_usd=max_cost_usd)


def resumable(failure, result):
    """A failed attempt that may be resent: an unbilled 429, or a 503 with no usage.

    A 503 means the service did not process the request. The provider marks every
    5xx ambiguous, so this is a deliberate exception for 503 only.
    """
    if result is not None:
        return False
    if failure.get("status_code") == 429:
        return bool(failure.get("retryable")) and not failure.get("ambiguous")
    return failure.get("status_code") == 503


RETRY_NOTE = "Also resends after a 503 with no usage, up to three attempts per request."


def run_requests(directory, plan, requests, model, version, runner_file, system_for, output_for,
                 summarize_fn, *, environment, max_cost_usd):
    """Journaled, resumable, cost-capped execution of a frozen request schedule."""
    parameters = {"kind": version + "-execution", "plan_sha256": digest(plan), "model": model,
                  "spec": providers.MODEL_SPECS[model], "runner_sha256": _hash_file(runner_file),
                  "provider_sha256": _hash_file(providers.__file__), "max_cost_usd": max_cost_usd,
                  "retry_policy": "Up to three safe unbilled 429 attempts; stop on anything else."}
    run_id = digest({k: v for k, v in parameters.items() if k != "runner_sha256"})
    run = directory / f"run-{run_id}"
    private_directory(run)
    if not (run / "parameters.json").exists():
        freeze_json(run / "parameters.json", parameters)
    with _lock(run / "writer.lock"):
        records = _read_prefix(run, requests, run_id)
        attempts = _read_attempts(run)
        report = {"run_id": run_id, "parameters": parameters, "status": "running",
                  "started_at": _now(), "retry_note": RETRY_NOTE}
        if (run / "in-flight.json").exists():
            report.update(status="blocked", blocked_reason="uncertain_in_flight")
        if any(a["request"]["index"] >= len(records)
               and not resumable(a["failure"], a.get("result")) for a in attempts):
            report.update(status="blocked", blocked_reason="unresolved_failed_attempt")
        started = time.monotonic()

        def persist():
            report.update(summarize_fn(records, time.monotonic() - started, attempts,
                                       len(requests)), updated_at=_now())
            _atomic(run / "report.json", report)

        spec = providers.MODEL_SPECS[model]
        for index in range(len(records), len(requests)):
            if report["status"] == "blocked":
                break
            sample = requests[index]
            system = system_for(sample["arm"])
            reserve = ((len(sample["user"].encode()) + len(system.encode()) + 256)
                       * spec["prices"]["input"]
                       + spec["settings"]["max_output_tokens"] * spec["prices"]["output"]) / 1e6
            spent = sum(r.get("estimated_cost_usd") or 0 for r in records)
            if spent + reserve > max_cost_usd:
                report.update(status="blocked", blocked_reason="cost_ceiling")
                break
            result, seconds = None, 0
            prior = sum(a["request"]["index"] == index for a in attempts)
            if prior >= 3:
                report.update(status="blocked", blocked_reason="retries_exhausted")
                break
            for attempt in range(prior, 3):
                marker = {"run_id": run_id, "index": index, "sha256": sample["sha256"],
                          "arm": sample["arm"], "started_at": _now(), "attempt_id": uuid4().hex}
                _atomic(run / "in-flight.json", marker)
                began = time.monotonic()
                try:
                    result = _safe_result(providers.classify(
                        model, system, sample["user"], environment,
                        output=output_for(sample["arm"])))
                    seconds += time.monotonic() - began
                    break
                except providers.ProviderError as error:
                    seconds += time.monotonic() - began
                    _record_attempt(run, _failure(error), error.result)
                    attempts[:] = _read_attempts(run)
                    if resumable(_failure(error), error.result) and attempt < 2:
                        time.sleep(max(2 ** attempt, error.retry_after or 0))
                        continue
                    report.update(status="blocked", blocked_reason="provider_failure",
                                  failure=_failure(error))
                    break
                except Exception:
                    report.update(status="blocked", blocked_reason="uncertain_in_flight")
                    break
            if result is None:
                break
            record = {**result, **{k: sample[k] for k in (
                "index", "source_index", "sha256", "effective_sha256", "expected", "arm",
                "cohort", "input_sha256")}, "run_id": run_id, "started_at": marker["started_at"],
                "ended_at": _now(), "wall_seconds": seconds, "request_attempts": attempt + 1}
            _atomic(run / f"row-{index:04d}.json", record)
            records.append(record)
            (run / "in-flight.json").unlink()
            _sync_directory(run)
            reason = _quality_failure(record, index)
            if reason:
                report.update(status="blocked", blocked_reason=reason)
            if index % 25 == 0:
                persist()
        if len(records) == len(requests) and report["status"] != "blocked":
            report["status"] = "complete"
        elif report["status"] == "running":
            report["status"] = "blocked"
        report["complete"] = report["status"] == "complete"
        report["ended_at"] = _now()
        persist()
        return report


def estimate(plan, items, model):
    spec = providers.MODEL_SPECS[model]
    incoming = sum((len(text.encode()) + len(plan["system"].encode())) / 4 + 16
                   for item in items for text in item["inputs"].values())
    requests = len(items) * len(plan["caps"])
    return {"requests": requests, "estimated_cost_usd": round(
        (incoming * spec["prices"]["input"] + requests * 9 * spec["prices"]["output"]) / 1e6, 2),
        "basis": "UTF-8 bytes/4 input tokens, nine output tokens; not a quote."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("~/hamlet-data").expanduser())
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("source_plan", type=Path, help="Frozen domain-mismatch plan.json")
    run = commands.add_parser("run")
    run.add_argument("plan_dir", type=Path)
    run.add_argument("--model", required=True, choices=MODELS)
    run.add_argument("--max-cost-usd", type=float, default=10)
    run.add_argument("--execute", action="store_true", help="Authorize paid model requests.")
    args = parser.parse_args(argv)
    os.umask(0o077)
    if args.command == "prepare":
        directory = prepare(args.data_root, args.source_plan)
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
    summary["arms"] = {cap: {"ham_fp": arm["confusion"].get("ham_as_spam", 0),
                             "spam_recall": arm["spam_recall"]}
                       for cap, arm in report["arms"].items()}
    summary["changes"] = report["changes_vs_4000"]
    print(json.dumps(summary, indent=2))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

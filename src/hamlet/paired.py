"""Resumable, paid execution of frozen development-only prompt pairs."""

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import time
from uuid import uuid4

from . import domain_mismatch, prompts, providers
from .acceptance import assert_not_reserved, digest, freeze_json, load_reservation, private_path
from .config import read_environment
from .hosted import (
    _atomic, _failure, _hash_file, _lock, _now, _quality_failure, _read_attempts,
    _read_prefix, _record_attempt, _safe_result, _sync_directory, summarize_hosted,
)
from .label_neighbors import manifest_records, valid_sha
from .store import private_directory


MODELS = ("gpt-6.1-terra", "gpt-6.2-sol")
ARMS = ("baseline", "domain_mismatch")


def load_plan(root, path):
    root = Path(root).expanduser().resolve()
    path = private_path(root, path)
    plan = json.loads(path.read_bytes())
    if (plan.get("kind") != domain_mismatch.VERSION
            or path.parent.name != "domain-mismatch-" + digest(plan)):
        raise ValueError("Invalid frozen experiment identity")
    reservation = load_reservation(root)
    if reservation is None or digest(reservation) != plan["acceptance_reservation_sha256"]:
        raise ValueError("Acceptance reservation changed")
    for key, implementation in (
            ("implementation_sha256", domain_mismatch.__file__),
            ("renderer_sha256", prompts.__file__),
            ("html_extractor_sha256", Path(prompts.__file__).with_name("grouping.py"))):
        if _hash_file(implementation) != plan[key]:
            raise ValueError("Prepared implementation changed")
    inputs = private_path(root, path.parent / plan["inputs_file"])
    if inputs.parent != path.parent or _hash_file(inputs) != plan["inputs_sha256"]:
        raise ValueError("Frozen experiment inputs changed")
    rows = [json.loads(line) for line in inputs.read_text().splitlines()]
    if (len(rows) != plan["messages"] or not rows
            or dict(Counter(row["expected"] for row in rows)) != plan["labels"]):
        raise ValueError("Prepared cohort differs")
    identities = set()
    for index, row in enumerate(rows):
        key = row["account"], row["sha256"]
        if (row["index"] != index or key in identities
                or row["expected"] not in ("ham", "spam")
                or hashlib.sha256(row["user"].encode()).hexdigest() != row["input_sha256"]):
            raise ValueError("Prepared input identity differs")
        identities.add(key)
    split = private_path(root, root / reservation["split_manifest_path"])
    if _hash_file(split) != plan["split_manifest_sha256"]:
        raise ValueError("Frozen split changed")
    development = {}
    for record in manifest_records(split):
        key = record["account"], record["sha256"]
        if key in identities:
            if record["partition"] != "development" or key in development:
                raise ValueError("Experiment source is not unique development mail")
            development[key] = record
    for row in rows:
        record = development.get((row["account"], row["sha256"]), {})
        if any(record.get(field) != row[field]
               for field in ("sha256", "effective_sha256", "component_id")):
            raise ValueError("Experiment differs from frozen development membership")
    assert_not_reserved(root, development.values())
    return plan, rows


def estimate(plan, rows, models=MODELS):
    """Planning estimate only: UTF-8 bytes / 4 and historical nine-token labels."""
    incoming = sum(
        (len(row["user"].encode()) + len(plan["arms"][arm]["system"].encode())) / 4 + 16
        for row in rows for arm in ARMS)
    return {
        model: {
            "requests": len(rows) * 2,
            "estimated_input_tokens": math.ceil(incoming),
            "estimated_output_tokens": len(rows) * 2 * 9,
            "estimated_cost_usd": (
                incoming * providers.MODEL_SPECS[model]["prices"]["input"]
                + len(rows) * 2 * 9 * providers.MODEL_SPECS[model]["prices"]["output"]) / 1e6,
            "basis": "Approximate bytes/4 input tokens; nine output tokens from prior runs; no cache savings.",
            "not_a_quote_or_upper_bound": True,
        } for model in models
    }


def schedule(rows, round_number):
    requests = []
    for row in rows:
        arms = ARMS if (row["index"] + round_number - 1) % 2 == 0 else ARMS[::-1]
        for arm in arms:
            requests.append({**row, "source_index": row["index"],
                             "index": len(requests), "arm": arm, "label": row["expected"]})
    return requests


def paired_changes(records):
    by_source = {}
    for row in records:
        by_source.setdefault(row["source_index"], {})[row["arm"]] = row
    counts = Counter()
    new_ham_errors = []
    for pair in by_source.values():
        if set(pair) != set(ARMS):
            continue
        baseline, variant = (pair[arm] for arm in ARMS)
        expected = baseline["expected"]
        a, b = baseline["predicted"], variant["predicted"]
        counts["paired_messages"] += 1
        counts["prediction_changes"] += a != b
        counts["corrected_errors"] += a != expected and b == expected
        counts["new_errors"] += a == expected and b != expected
        if expected == "ham":
            counts["new_ham_false_positives"] += a != "spam" and b == "spam"
            counts["fixed_ham_false_positives"] += a == "spam" and b != "spam"
            if a != "spam" and b == "spam":
                new_ham_errors.append({
                    key: variant[key] for key in ("sha256", "source_index", "cohort")})
        else:
            counts["new_spam_detections"] += a != "spam" and b == "spam"
            counts["lost_spam_detections"] += a == "spam" and b != "spam"
    return {**dict(counts), "new_ham_error_sources": new_ham_errors}


def summarize(records, elapsed, attempts, total, *, latency_statistics=True):
    report = summarize_hosted(records, elapsed, attempts, latency_statistics=latency_statistics)
    report["total"] = total
    report["arms"] = {}
    for arm in ARMS:
        selected = [row for row in records if row["arm"] == arm]
        arm_attempts = (
            [row for row in attempts if row["request"].get("arm") == arm]
            if latency_statistics else ())
        summary = summarize_hosted(
            selected, sum(row["wall_seconds"] for row in selected), arm_attempts,
            latency_statistics=latency_statistics)
        summary["total"] = total // 2
        report["arms"][arm] = summary
    report["paired_changes"] = paired_changes(records)
    report["cohorts"] = {
        cohort: {
            "arms": {
                arm: summarize_hosted(
                    [r for r in records if r["cohort"] == cohort and r["arm"] == arm], 0,
                    latency_statistics=latency_statistics)
                for arm in ARMS},
            "paired_changes": paired_changes([r for r in records if r["cohort"] == cohort]),
        } for cohort in sorted({row["cohort"] for row in records})
    }
    for cohort in report["cohorts"].values():
        for summary in cohort["arms"].values():
            summary["total"] = summary["completed"]
    return report


def evaluate(plan_path, root, *, models=MODELS, round_number=1, environment=None,
             max_cost_usd=30, resume_run=None, retry_uncertain=False):
    if (type(round_number) is not int or round_number not in (1, 2)
            or not math.isfinite(max_cost_usd) or max_cost_usd <= 0):
        raise ValueError("Select round 1 or 2 and a positive cost ceiling")
    models = list(dict.fromkeys(models))
    if not models or any(model not in MODELS for model in models):
        raise ValueError("Select Terra and/or Sol")
    if ((resume_run is not None and (not valid_sha(resume_run) or len(models) != 1))
            or (retry_uncertain and resume_run is None)):
        raise ValueError("Explicit recovery requires one existing run")
    root = Path(root).expanduser().resolve()
    runs = private_path(root, root / "runs")
    private_directory(runs)
    plan, rows = load_plan(root, plan_path)
    requests = schedule(rows, round_number)
    environment = {} if environment is None else environment
    common = {
        "kind": "domain-mismatch-paired-execution-v1", "plan_sha256": digest(plan),
        "round": round_number, "runner_sha256": _hash_file(__file__),
        "provider_sha256": _hash_file(providers.__file__),
        "journal_helpers_sha256": _hash_file(Path(__file__).with_name("hosted.py")),
        "order": "Alternate first arm by source index; reverse first-arm order in round 2.",
        "retry_policy": "Up to three safe unbilled 429 attempts; stop on ambiguous or other failures.",
        "max_cost_usd": max_cost_usd,
    }
    batch_id = digest({**common, "models": models})
    progress_path = private_path(root, runs / f"paired-progress-{batch_id}.json")
    progress = {"plan_sha256": digest(plan), "round": round_number,
                "status": "running", "models": {}, "updated_at": _now(),
                "progress_path": str(progress_path)}
    with _lock(runs / "hosted-writer.lock"):
        reports = {}
        contexts = {}
        for model in models:
            parameters = {**common, "model": model, "spec": providers.MODEL_SPECS[model]}
            if resume_run is not None:
                path = private_path(root, runs / f"paired-{resume_run}" / "parameters.json")
                frozen = json.loads(path.read_bytes())
                if (digest(frozen) != resume_run or set(frozen) != set(parameters)
                        or any(frozen[key] != value for key, value in parameters.items()
                               if key != "runner_sha256")):
                    raise ValueError("Recovery must preserve frozen inputs, provider, settings and policy")
                parameters = frozen
            run_id = digest(parameters)
            directory = private_path(root, runs / f"paired-{run_id}")
            private_directory(directory)
            freeze_json(directory / "parameters.json", parameters)
            records = _read_prefix(directory, requests, run_id)
            for record, request in zip(records, requests):
                if any(record.get(key) != request[key]
                       for key in ("arm", "source_index", "input_sha256", "cohort")):
                    raise ValueError("Persisted pair order/input differs")
            path = directory / "report.json"
            previous = json.loads(path.read_bytes()) if path.exists() else {}
            if previous and (previous.get("run_id") != run_id
                             or previous.get("parameters") != parameters
                             or previous.get("completed", 0) > len(records)):
                raise ValueError("Persisted pair report differs")
            marker_path = directory / "in-flight.json"
            if marker_path.exists():
                marker = json.loads(marker_path.read_bytes())
                index = marker.get("index")
                if (marker.get("run_id") != run_id or type(index) is not int
                        or not 0 <= index < len(requests) or index > len(records)
                        or marker.get("sha256") != requests[index]["sha256"]
                        or marker.get("arm") != requests[index]["arm"]):
                    raise ValueError("Invalid paired in-flight marker")
                if index == len(records):
                    previous.update(status="blocked", blocked_reason="uncertain_in_flight")
                else:
                    marker_path.unlink()
                    _sync_directory(directory)
            attempts = _read_attempts(directory)
            pending_attempts = [
                attempt for attempt in attempts
                if attempt["request"]["index"] >= len(records)]
            if retry_uncertain:
                if len(pending_attempts) != 1 or marker_path.exists():
                    raise ValueError("Recovery requires exactly one journaled uncertain attempt")
                failed = pending_attempts[0]
                failure = failed["failure"]
                if (failed["request"].get("run_id") != run_id
                        or failed["request"].get("index") != len(records)
                        or failure.get("message") != "transport_error"
                        or failure.get("cause") != "dns" or failure.get("retryable") is not True
                        or failed.get("result") is not None):
                    raise ValueError("This recovery authorization covers only the reviewed DNS failure")
                recovery = {
                    "run_id": run_id, "index": len(records),
                    "attempt_id": failed["request"]["attempt_id"],
                    "authorization": "Explicit --retry-uncertain after user approval of one uncertain retry.",
                    "runner_sha256": common["runner_sha256"],
                    "frozen_parameters_sha256": digest(parameters),
                    "prior_report": previous,
                    "failed_attempt_sha256": digest(failed),
                    "billing_policy": "Retain the original possibly billed attempt and unknown charge.",
                }
                freeze_json(directory / f"recovery-{digest(recovery)}.json", recovery)
            authorized = set()
            for path in directory.glob("recovery-*.json"):
                recovery = json.loads(path.read_bytes())
                if (path.name != f"recovery-{digest(recovery)}.json"
                        or recovery.get("run_id") != run_id
                        or recovery.get("frozen_parameters_sha256") != digest(parameters)):
                    raise ValueError("Invalid persisted recovery authorization")
                for failed in pending_attempts:
                    if (recovery.get("index") == len(records)
                            and recovery.get("attempt_id") == failed["request"]["attempt_id"]
                            and recovery.get("failed_attempt_sha256") == digest(failed)):
                        authorized.add(recovery["attempt_id"])
            if (pending_attempts and len(authorized) == len(pending_attempts)
                    and not marker_path.exists()):
                previous.update(status="pending")
                previous.pop("blocked_reason", None)
                previous.pop("failure", None)
            for attempt in pending_attempts:
                failure = attempt["failure"]
                if attempt["request"]["attempt_id"] in authorized:
                    continue
                if (attempt["request"]["index"] != len(records)
                        or failure.get("status_code") != 429
                        or failure.get("retryable") is not True
                        or failure.get("ambiguous") is not False
                        or attempt.get("result") is not None):
                    previous.update(status="blocked", blocked_reason="unresolved_failed_attempt")
            if len(pending_attempts) >= 3:
                previous.update(status="blocked", blocked_reason="exhausted_safe_retries")
            elapsed = max(previous.get("timing", {}).get("wall_seconds", 0),
                          sum(row["wall_seconds"] for row in records))
            report = {
                **summarize(records, elapsed, attempts, len(requests)),
                "run_id": run_id, "parameters": parameters,
                "status": previous.get("status", "pending"),
                "started_at": previous.get("started_at"), "updated_at": _now(),
                "complete": False,
            }
            if previous.get("blocked_reason"):
                report["blocked_reason"] = previous["blocked_reason"]
            if previous.get("failure"):
                report["failure"] = previous["failure"]
            for record in records:
                reason = _quality_failure(record, record["source_index"])
                if reason:
                    report.update(status="blocked", blocked_reason=reason)
            if len(records) == len(requests) and report["status"] != "blocked":
                report.update(status="complete", complete=True)
            reports[model] = report
            contexts[model] = (directory, records, attempts)

        selected_ids = {report["run_id"] for report in reports.values()}
        prior_other_cost = 0
        for path in runs.glob("paired-*/report.json"):
            other = json.loads(private_path(root, path).read_bytes())
            parameters = other.get("parameters", {})
            if (parameters.get("plan_sha256") == digest(plan)
                    and parameters.get("round") == round_number
                    and other.get("run_id") not in selected_ids):
                prior_other_cost += other["cost"]["estimated_cost_usd"]
        progress["prior_other_run_cost_usd"] = prior_other_cost

        def persist(model):
            report = reports[model]
            unresolved = (contexts[model][0] / "in-flight.json").exists()
            report["unresolved_requests"] = int(unresolved)
            if unresolved:
                report["cost"].update(usage_complete=False, estimate_may_omit_billed_requests=True)
            report["updated_at"] = _now()
            _atomic(contexts[model][0] / "report.json", report)
            progress["models"][model] = {
                "run_id": report["run_id"], "completed": report["completed"],
                "total": len(requests), "status": report["status"],
                "estimated_cost_usd": report["cost"]["estimated_cost_usd"],
                "usage_complete": report["cost"]["usage_complete"],
                "blocked_reason": report.get("blocked_reason"),
            }
            progress["completed"] = sum(r["completed"] for r in progress["models"].values())
            progress["total"] = len(requests) * len(models)
            progress["estimated_cost_usd"] = prior_other_cost + sum(
                r["cost"]["estimated_cost_usd"] for r in reports.values())
            progress["updated_at"] = _now()
            _atomic(progress_path, progress)

        for model in models:
            persist(model)
        for model in models:
            report = reports[model]
            if report["complete"] or report["status"] == "blocked":
                continue
            directory, records, attempts = contexts[model]
            report.update(status="running", started_at=report["started_at"] or _now())
            started = time.monotonic()
            prior_elapsed = report["timing"]["wall_seconds"]
            persist(model)
            for index in range(len(records), len(requests)):
                sample = requests[index]
                arm = sample["arm"]
                spec = providers.MODEL_SPECS[model]
                # Byte-count input allowance and maximum output reserve protect the ceiling.
                request_reserve = (
                    (len(sample["user"].encode()) + len(plan["arms"][arm]["system"].encode()) + 256)
                    * spec["prices"]["input"]
                    + spec["settings"]["max_output_tokens"] * spec["prices"]["output"]) / 1e6
                if progress["estimated_cost_usd"] + request_reserve > max_cost_usd:
                    report.update(status="blocked", blocked_reason="cost_ceiling")
                    break
                seconds = 0
                result = None
                prior_attempts = sum(
                    attempt["request"]["index"] == index for attempt in attempts)
                for attempt in range(prior_attempts, 3):
                    marker = {"run_id": report["run_id"], "index": index,
                              "sha256": sample["sha256"], "arm": arm,
                              "started_at": _now(), "attempt_id": uuid4().hex}
                    _atomic(directory / "in-flight.json", marker)
                    call_started = time.monotonic()
                    try:
                        request = domain_mismatch.messages(plan, sample, arm)
                        result = _safe_result(providers.classify(
                            model, request[0]["content"], request[1]["content"], environment))
                        seconds += time.monotonic() - call_started
                        break
                    except providers.ProviderError as error:
                        seconds += time.monotonic() - call_started
                        _record_attempt(directory, _failure(error), error.result)
                        attempts[:] = _read_attempts(directory)
                        if (error.status_code == 429 and error.retryable and not error.ambiguous
                                and error.result is None and attempt < 2):
                            time.sleep(max(2 ** attempt, error.retry_after or 0))
                            continue
                        report.update(status="blocked", blocked_reason="provider_failure",
                                      failure=_failure(error))
                        break
                    except Exception:
                        report.update(status="blocked", blocked_reason="uncertain_in_flight")
                        break
                if result is not None:
                    record = {
                        **result, **{key: sample[key] for key in (
                            "index", "source_index", "sha256", "effective_sha256",
                            "expected", "arm", "cohort", "input_sha256")},
                        "run_id": report["run_id"], "started_at": marker["started_at"],
                        "ended_at": _now(), "wall_seconds": seconds, "request_attempts": attempt + 1,
                    }
                    _atomic(directory / f"row-{index:04d}.json", record)
                    records.append(record)
                    (directory / "in-flight.json").unlink()
                    _sync_directory(directory)
                    reason = _quality_failure(record, sample["source_index"])
                    if reason:
                        report.update(status="blocked", blocked_reason=reason)
                report.update(summarize(
                    records, prior_elapsed + time.monotonic() - started, attempts, len(requests)))
                persist(model)
                if report["status"] == "blocked":
                    break
            report.update(summarize(
                records, prior_elapsed + time.monotonic() - started, attempts, len(requests)))
            report["complete"] = len(records) == len(requests) and report["status"] != "blocked"
            report.update(status="complete" if report["complete"] else "blocked", ended_at=_now())
            persist(model)
        progress["status"] = "complete" if all(r["complete"] for r in reports.values()) else "blocked"
        progress["updated_at"] = _now()
        _atomic(progress_path, progress)
        return {**progress, "reports": reports}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--data-root", type=Path, default=Path("~/hamlet-data").expanduser())
    parser.add_argument("--model", action="append", choices=MODELS)
    parser.add_argument("--round", type=int, choices=(1, 2), default=1)
    parser.add_argument("--max-cost-usd", type=float, default=30)
    parser.add_argument("--resume-run", help="Existing run SHA; preserve parameters after runner-only changes.")
    parser.add_argument("--retry-uncertain", action="store_true",
                        help="After approval, retry one reviewed DNS failure; retain unknown billing.")
    parser.add_argument("--execute", action="store_true", help="Authorize paid model requests.")
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        if not args.execute:
            plan, rows = load_plan(args.data_root, args.plan)
            result = {"status": "estimate-only", "models": estimate(plan, rows, args.model or MODELS)}
        else:
            result = evaluate(
                args.plan, args.data_root, models=args.model or MODELS,
                round_number=args.round, max_cost_usd=args.max_cost_usd,
                resume_run=args.resume_run, retry_uncertain=args.retry_uncertain,
                environment=read_environment())
            result.pop("reports")
        print(json.dumps(result, indent=2))
        return 0 if result["status"] != "blocked" else 1
    except Exception:
        print("Paired experiment stopped. Inspect private artifacts; no automatic ambiguous retry.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

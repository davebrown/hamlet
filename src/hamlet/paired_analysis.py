"""Verify and summarize completed paired development runs without model calls."""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path

from . import paired
from .acceptance import digest, freeze_json, private_path
from .hosted import _read_attempts, _read_prefix


def discordance_p(first, second):
    """Descriptive exact McNemar p-value; source independence is not established."""
    total = first + second
    return min(1.0, 2 * sum(math.comb(total, k) for k in range(min(first, second) + 1))
               / 2 ** total)


def repeat_decision(report):
    if not report.get("complete"):
        return {"repeat": False, "reason": "Incomplete/blocked: resolve execution, not a statistical repeat."}
    baseline, variant = (report["arms"][arm] for arm in paired.ARMS)
    fp_delta = (variant["confusion"].get("ham_as_spam", 0)
                - baseline["confusion"].get("ham_as_spam", 0))
    spam_delta = (variant["confusion"].get("spam_as_spam", 0)
                  - baseline["confusion"].get("spam_as_spam", 0))
    advances = (fp_delta <= 0
                and variant["invalid_or_failed"] <= baseline["invalid_or_failed"]
                and variant["spam_recall"] >= .95)
    changes = report["paired_changes"]
    ham_p = discordance_p(
        changes.get("new_ham_false_positives", 0), changes.get("fixed_ham_false_positives", 0))
    spam_p = discordance_p(
        changes.get("new_spam_detections", 0), changes.get("lost_spam_detections", 0))
    result = {
        "advance_rule_pass": advances, "ham_fp_delta": fp_delta,
        "spam_true_positive_delta": spam_delta,
        "ham_discordance_p_descriptive": ham_p, "spam_discordance_p_descriptive": spam_p,
        "p_value_limitation": "No independence guarantee, multiplicity correction or release inference.",
    }
    if not advances:
        return {**result, "repeat": False,
                "reason": "Variant fails the predeclared development rule; do not advance it."}
    if not (fp_delta < 0 or spam_delta > 0):
        return {**result, "repeat": False,
                "reason": "No observed improvement; retain baseline rather than spend on confirmation."}
    small = ((fp_delta < 0 and abs(fp_delta) <= 2)
             or (fp_delta == 0 and spam_delta <= 10)
             or (ham_p > .05 and spam_p > .05)
             or changes.get("new_ham_false_positives", 0) > 0)
    return {**result, "repeat": small,
            "reason": ("One additional full paired pass to check a small/mixed apparent benefit."
                       if small else "Larger observed benefit; no automatic repeat. Still development evidence.")}


def _verified_run(root, plan, inputs, model, round_number):
    matches = []
    for path in (root / "runs").glob("paired-*/parameters.json"):
        parameters = json.loads(private_path(root, path).read_bytes())
        if (parameters.get("plan_sha256") == digest(plan)
                and parameters.get("model") == model and parameters.get("round") == round_number):
            matches.append((path.parent, parameters))
    if len(matches) != 1:
        raise ValueError("Select exactly one execution per model/round before analysis")
    directory, parameters = matches[0]
    run_id = digest(parameters)
    if directory.name != "paired-" + run_id:
        raise ValueError("Execution parameter identity differs")
    requests = paired.schedule(inputs, round_number)
    records = _read_prefix(directory, requests, run_id)
    for record, request in zip(records, requests):
        if any(record.get(key) != request[key]
               for key in ("arm", "source_index", "input_sha256", "cohort")):
            raise ValueError("Paired journal differs")
    report_bytes = (directory / "report.json").read_bytes()
    report = json.loads(report_bytes)
    if (not report.get("complete") or len(records) != len(requests)
            or report["run_id"] != run_id or report["parameters"] != parameters):
        raise ValueError("Only complete verified runs can be analyzed")
    attempts = _read_attempts(directory)
    # Verify the saved schema without backfilling immutable historical reports.
    reconstructed = paired.summarize(
        records, report["timing"]["wall_seconds"], attempts, len(requests),
        latency_statistics="request_sample_count" in report["timing"])
    if any(report.get(key) != value for key, value in reconstructed.items()):
        raise ValueError("Stored report does not match journals")
    prices = parameters["spec"]["prices"]
    usage_rows = [*records, *(a["result"] for a in attempts if a["may_be_billed"] and a["result"])]
    for row in usage_rows:
        if not row.get("usage_complete"):
            continue
        calculated = (
            row["uncached_input_tokens"] * prices["input"]
            + row["cached_input_tokens"] * prices["cached_input"]
            + row["cache_write_short_tokens"] * prices.get("cache_write_30m", 0)
            + row["cache_write_long_tokens"] * prices.get("cache_write_12h", 0)
            + row["output_tokens"] * prices["output"]) / 1e6
        if not math.isclose(calculated, row["estimated_cost_usd"], abs_tol=1e-10):
            raise ValueError("Usage cost does not match frozen prices")
    journal_hash = hashlib.sha256()
    for path in sorted(directory.glob("row-*.json")):
        journal_hash.update(path.read_bytes())
    return {
        "run_id": run_id, "round": round_number,
        "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
        "journal_sha256": journal_hash.hexdigest(),
        "arms": report["arms"], "paired_changes": report["paired_changes"],
        "cohorts": report["cohorts"], "cost": report["cost"],
        "timing": report["timing"], "failed_request_attempts": report["failed_request_attempts"],
        "returned_models": dict(Counter(r["returned_model"] for r in records)),
        "repeat_assessment": repeat_decision(report),
    }, records


def analyze(plan_path, root, *, models=paired.MODELS, rounds=(1,)):
    root = Path(root).expanduser().resolve()
    plan_path = private_path(root, plan_path)
    plan, inputs = paired.load_plan(root, plan_path)
    results = {}
    for model in models:
        summaries, journals = {}, {}
        for round_number in rounds:
            summaries[str(round_number)], journals[round_number] = _verified_run(
                root, plan, inputs, model, round_number)
        result = {"rounds": summaries}
        if 1 in journals and 2 in journals:
            noise = {}
            for arm in paired.ARMS:
                first = {r["source_index"]: r for r in journals[1] if r["arm"] == arm}
                second = {r["source_index"]: r for r in journals[2] if r["arm"] == arm}
                if set(first) != set(second):
                    raise ValueError("Repeated mail identities differ")
                changed = [first[i] for i in first
                           if first[i]["predicted"] != second[i]["predicted"]]
                noise[arm] = {
                    "same_unique_messages": len(first),
                    "changed_predictions": len(changed),
                    "changed_ham_predictions": sum(r["expected"] == "ham" for r in changed),
                    "changed_spam_predictions": sum(r["expected"] == "spam" for r in changed),
                }
            result["run_to_run_noise"] = noise
        results[model] = result
    value = {
        "kind": "domain-mismatch-paired-analysis-v1", "plan_sha256": digest(plan),
        "analysis_implementation_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "models": results, "unique_messages_per_arm": len(inputs),
        "limitations": [
            "Reviewed development diagnostics, not blind release or vendor-comparison evidence.",
            "Random audits and targeted neighbors are separate cohorts; campaigns can be dependent.",
            "Repeats measure stability, not extra independent mail; do not pool their denominators.",
            "Inspect each new ham false positive and any usage/failure or model-revision differences.",
            "At most one optional complete repeat per model; no cherry-picked reruns or iterative testing.",
        ],
    }
    analysis_id = digest(value)
    path = plan_path.parent / f"analysis-{analysis_id}.json"
    freeze_json(path, value)
    return path, value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--data-root", type=Path, default=Path("~/hamlet-data").expanduser())
    parser.add_argument("--model", action="append", choices=paired.MODELS)
    parser.add_argument("--round", type=int, action="append", choices=(1, 2))
    args = parser.parse_args(argv)
    try:
        path, value = analyze(
            args.plan, args.data_root, models=args.model or paired.MODELS,
            rounds=tuple(dict.fromkeys(args.round or (1,))))
        print(json.dumps({
            "analysis_path": str(path),
            "models": {model: {
                round_number: row["repeat_assessment"]
                for round_number, row in result["rounds"].items()}
                for model, result in value["models"].items()},
        }, indent=2))
        return 0
    except Exception:
        print("Paired analysis stopped. Check complete journals, frozen identities and billing metadata.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""SpamAssassin baseline and offline cascade simulation. Read-only; no model calls.

Ground truth is the latest active human review. SpamAssassin outcomes come from
indexed delivery headers (verdict/score) and from export folders (routing).
"""

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import sqlite3

from .acceptance import digest, freeze_json
from .evaluation import upper_binomial
from .spamassassin_metadata import INDEX_VERSION

VERSION = "sa-baseline-v1"
MESSAGES_PER_MONTH = 3040  # 100 emails/day
HIGH = (5, 6, 8, 10, 12, 15, math.inf)
LOW = (-math.inf, -5, -2, 0, 1, 2)
DEFAULT_RUNS = {
    "sol": "paired-ebae5b721f14dfb198f20aed6c2d51e13903d8e3a8c466c4ec89a55a4aaaf177",
    "terra": "paired-760ebc976c6b89ef8559f6c161983969da2fe8a7be7d29fcb0e7d6ae41eec5ba",
}


def connect(root):
    db = sqlite3.connect(f"file:{Path(root) / 'corpus.sqlite'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def load(db, account):
    """One record per human-reviewed source: label, SA verdict/score, folders, year."""
    records, unsure = {}, 0
    for row in db.execute("""
        SELECT r.sha256, r.label FROM active_reviews r WHERE r.account=? AND r.id=(
            SELECT MAX(r2.id) FROM active_reviews r2
            WHERE r2.account=r.account AND r2.sha256=r.sha256)""", (account,)):
        if row["label"] in ("ham", "spam"):
            records[row["sha256"]] = {"label": row["label"], "verdict": None, "score": None,
                                      "folders": set(), "year": None, "random": False}
        else:
            unsure += 1
    for row in db.execute(
            "SELECT artifact_sha256 sha, verdict, score FROM spamassassin_metadata "
            "WHERE index_version=?", (INDEX_VERSION,)):
        if row["sha"] in records:
            records[row["sha"]].update(verdict=row["verdict"], score=row["score"])
    for row in db.execute("SELECT sha256, folder, internal_date FROM entries WHERE account=?",
                          (account,)):
        if row["sha256"] in records:
            record = records[row["sha256"]]
            record["folders"].add(row["folder"])
            year = row["internal_date"][:4]
            record["year"] = min(filter(None, (record["year"], year)))
    for row in db.execute("""
        SELECT DISTINCT i.sha256 FROM review_ui_items i
        JOIN review_ui_queues q ON q.id=i.queue_id WHERE q.kind='random' AND q.account=?""",
                          (account,)):
        if row["sha256"] in records:
            records[row["sha256"]]["random"] = True
    return records, unsure


def sa_verdict(record):
    return record["verdict"] == "yes"


def sa_routing(record):
    # ham-sample can hold user-rescued false positives, so use the verdict there.
    folders = record["folders"]
    return "spam" in folders or ("ham-sample" in folders and sa_verdict(record))


def metrics(records, predict):
    count = Counter()
    for record in records:
        count[record["label"], bool(predict(record))] += 1
    ham, spam = count["ham", False] + count["ham", True], count["spam", False] + count["spam", True]
    fp, tp = count["ham", True], count["spam", True]
    return {"ham": ham, "ham_fp": fp, "fpr": fp / ham if ham else None,
            "fpr_upper_95": upper_binomial(fp, ham), "spam": spam, "spam_tp": tp,
            "recall": tp / spam if spam else None}


def band(score):
    if score is None:
        return "unscored"
    for limit, name in ((0, "<0"), (5, "0-5"), (10, "5-10")):
        if score < limit:
            return name
    return ">=10"


def baseline_report(records):
    random = [r for r in records.values() if r["random"]]
    bands = defaultdict(Counter)
    years = defaultdict(Counter)
    for record in random:
        bands[band(record["score"])][record["label"]] += 1
        if record["label"] == "spam":
            years[record["year"]]["spam"] += 1
            years[record["year"]]["caught"] += sa_verdict(record)
    return {"cohort": "random development audits", "messages": len(random),
            "sa_verdict": metrics(random, sa_verdict),
            "sa_routing": metrics(random, sa_routing),
            "score_bands": {name: dict(bands[name]) for name in sorted(bands)},
            "spam_caught_by_year": {year: dict(years[year]) for year in sorted(years)}}


def folder_trend(db, account):
    """Corpus folder counts by year: Junk and ham-sample are lower bounds on SA errors."""
    trend = defaultdict(Counter)
    for row in db.execute("""
        SELECT substr(internal_date,1,4) year, folder, COUNT(*) n FROM entries
        WHERE account=? GROUP BY 1,2""", (account,)):
        trend[row["year"]][row["folder"]] = row["n"]
    return {year: dict(trend[year]) for year in sorted(trend)}


def load_predictions(root, run):
    """Baseline-arm predictions and mean cost per request from a paired run."""
    directory = Path(root) / "runs" / run
    predictions = {}
    for path in sorted(directory.glob("row-*.json")):
        row = json.loads(path.read_text())
        if row["arm"] == "baseline" and row["predicted"] in ("ham", "spam"):
            predictions[row["sha256"]] = row["predicted"] == "spam"
    arm = json.loads((directory / "report.json").read_text())["arms"]["baseline"]
    return predictions, arm["cost"]["estimated_cost_usd"] / arm["completed"]


def cascade(high, low, model):
    """SA decides outside [low, high); the model decides inside and for unscored mail."""
    def predict(record):
        score = record["score"]
        if score is None:
            return model(record)
        if score >= high:
            return True
        if score < low:
            return False
        return model(record)
    return predict


def calls(records, high, low):
    return sum(r["score"] is None or low <= r["score"] < high for r in records)


def cascade_report(records, predictions, costs):
    shared = set.intersection(*(set(p) for p in predictions.values()))
    cohort = [dict(records[sha], sha256=sha) for sha in sorted(shared)
              if sha in records and records[sha]["random"]]
    models = {name: (lambda r, p=p: p[r["sha256"]]) for name, p in predictions.items()}
    names = sorted(models)
    if len(names) == 2:
        first, second = (models[name] for name in names)
        models["both"] = lambda r: first(r) and second(r)
        costs = dict(costs, both=sum(costs[name] for name in names))
    rows = [dict(policy="SA verdict", calls=0, monthly_usd=0, **metrics(cohort, sa_verdict))]
    for name, model in models.items():
        rows.append(dict(policy=f"{name} alone", calls=len(cohort),
                         monthly_usd=round(costs[name] * MESSAGES_PER_MONTH, 2),
                         **metrics(cohort, model)))
        for high in HIGH:
            for low in LOW:
                if low >= high:
                    continue
                share = calls(cohort, high, low) / len(cohort)
                rows.append(dict(
                    policy=f"cascade {name} low={low} high={high}", model=name, low=low,
                    high=high, calls=calls(cohort, high, low),
                    monthly_usd=round(costs[name] * MESSAGES_PER_MONTH * share, 2),
                    **metrics(cohort, cascade(high, low, model))))
    return {"cohort": "random development audits with saved predictions",
            "messages": len(cohort), "cost_per_call_usd": costs, "policies": rows}


def frontier(rows):
    """Policies not beaten on ham FP, spam caught and cost by any other policy."""
    def beats(a, b):
        better = (a["ham_fp"] <= b["ham_fp"] and a["spam_tp"] >= b["spam_tp"]
                  and a["monthly_usd"] <= b["monthly_usd"])
        return better and (a["ham_fp"], -a["spam_tp"], a["monthly_usd"]) != (
            b["ham_fp"], -b["spam_tp"], b["monthly_usd"])
    return [r for r in rows if not any(beats(other, r) for other in rows)]


def _json(value):
    if isinstance(value, float) and math.isinf(value):
        return "inf" if value > 0 else "-inf"
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    if isinstance(value, set):
        return sorted(value)
    return value


def run(root, account, runs):
    db = connect(root)
    try:
        records, unsure = load(db, account)
        trend = folder_trend(db, account)
        review_high_water = db.execute("SELECT MAX(id) FROM reviews").fetchone()[0]
    finally:
        db.close()
    loaded = {name: load_predictions(root, run_id) for name, run_id in runs.items()}
    report = {"version": VERSION, "account": account, "review_high_water": review_high_water,
              "unsure_excluded": unsure, "baseline": baseline_report(records),
              "folder_trend": trend,
              "cascade": cascade_report(records, {n: p for n, (p, _) in loaded.items()},
                                        {n: c for n, (_, c) in loaded.items()}),
              "runs": runs}
    report["cascade"]["frontier"] = frontier(report["cascade"]["policies"])
    report = _json(report)
    path = Path(root) / "runs" / f"sa-baseline-{digest(report)}.json"
    freeze_json(path, report)
    return path, report


def _percent(value):
    return "-" if value is None else f"{100 * value:.2f}%"


def summary(report):
    lines = ["| Policy | Ham FP | FPR upper 95% | Spam caught | Recall | Model calls | $/user/mo |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    cascade_rows = report["cascade"]["policies"]
    shown = cascade_rows[:1 + sum(r["policy"].endswith("alone") for r in cascade_rows)]
    shown += [r for r in report["cascade"]["frontier"] if r not in shown]
    total = report["cascade"]["messages"]
    for r in shown:
        lines.append(f"| {r['policy']} | {r['ham_fp']}/{r['ham']} | {_percent(r['fpr_upper_95'])}"
                     f" | {r['spam_tp']}/{r['spam']} | {_percent(r['recall'])}"
                     f" | {_percent(r['calls'] / total)} | {r['monthly_usd']:.2f} |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", default=str(Path.home() / "hamlet-data"))
    parser.add_argument("--account", default="dave")
    parser.add_argument("--run", action="append", metavar="NAME=RUN_DIR",
                        help="paired run directory under runs/ (default: Sol and Terra)")
    args = parser.parse_args(argv)
    runs = dict(item.split("=", 1) for item in args.run) if args.run else DEFAULT_RUNS
    path, report = run(Path(args.data_root).expanduser(), args.account, runs)
    base = report["baseline"]
    for name in ("sa_verdict", "sa_routing"):
        m = base[name]
        print(f"{name}: ham FP {m['ham_fp']}/{m['ham']} (upper {_percent(m['fpr_upper_95'])}), "
              f"spam caught {m['spam_tp']}/{m['spam']} ({_percent(m['recall'])})")
    print(summary(report))
    print(f"report: {path}")


if __name__ == "__main__":
    main()

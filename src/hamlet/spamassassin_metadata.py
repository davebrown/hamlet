"""Rebuildable observations from archived headers, never trusted labels."""

from collections import Counter
from email import policy
from email.parser import BytesHeaderParser
import hashlib
import json
import math
import re

from .diagnostics import event


INDEX_VERSION = "spamassassin-headers-v1"
MAX_HEADER_BYTES = 1_000_000
_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"


def is_spamassassin_header(name):
    name = name.lower()
    return (name in ("x-spam", "x-spamassassin")
            or name.startswith(("x-spam-", "x-spamassassin-")))


def strip_spamassassin_headers(raw):
    """Remove only matching top-level header fields, preserving other wire bytes."""
    result = []
    dropping = False
    in_headers = True
    for line in raw.splitlines(keepends=True):
        if not in_headers:
            result.append(line)
        elif line.rstrip(b"\r\n") == b"":
            in_headers = False
            result.append(line)
        elif line.startswith((b" ", b"\t")):
            if not dropping:
                result.append(line)
        else:
            name, separator, _ = line.partition(b":")
            if not separator or not re.fullmatch(rb"[!-9;-~]+", name):
                in_headers = False
                result.append(line)
                continue
            dropping = is_spamassassin_header(name.decode("ascii"))
            if not dropping:
                result.append(line)
    return b"".join(result)


def extract_metadata(raw):
    prefix = raw[:MAX_HEADER_BYTES + 1]
    boundary = re.search(rb"\r?\n\r?\n|\r\r", prefix)
    warnings = set()
    if boundary:
        prefix = prefix[:boundary.end()]
    elif len(prefix) > MAX_HEADER_BYTES:
        prefix = prefix[:MAX_HEADER_BYTES]
        warnings.add("header_size_limit")
    headers = []
    try:
        message = BytesHeaderParser(policy=policy.compat32).parsebytes(prefix)
        warnings.update(type(defect).__name__ for defect in message.defects)
        headers = [{"name": name, "value": value}
                   for name, value in message.raw_items() if is_spamassassin_header(name)]
    except Exception as error:
        warnings.add(type(error).__name__)
    scores, required, verdicts, tests, versions = [], [], [], [], []
    for header in headers:
        name = header["name"].lower()
        value = " ".join(header["value"].split())
        if name == "x-spam-status":
            match = re.match(r"(yes|no)\b", value, re.I)
            if match:
                verdicts.append(match[1].lower())
            else:
                warnings.add("invalid_status")
            for key, target in (("score", scores), ("hits", scores), ("required", required)):
                for match in re.finditer(rf"\b{key}=({_NUMBER})(?=\s|$)", value, re.I):
                    number = float(match[1])
                    if math.isfinite(number):
                        target.append(number)
                    else:
                        warnings.add("invalid_numeric_value")
            match = re.search(r"\btests=(.*?)(?=\s+[a-z][a-z0-9_]*=|$)", value, re.I)
            if match:
                tests.extend(item.strip() for item in match[1].split(",") if item.strip())
        elif name == "x-spam-flag":
            if value.lower() in ("yes", "no"):
                verdicts.append(value.lower())
            else:
                warnings.add("invalid_flag")
        elif name == "x-spam-score":
            if re.fullmatch(_NUMBER, value):
                number = float(value)
                if math.isfinite(number):
                    scores.append(number)
                else:
                    warnings.add("invalid_numeric_value")
            else:
                warnings.add("invalid_score")
        elif name == "x-spam-checker-version":
            versions.append(value)

    def unique(values, name):
        values = set(values)
        if len(values) > 1:
            warnings.add("conflicting_" + name)
        return next(iter(values)) if len(values) == 1 else None

    result = {
        "headers": headers,
        "verdict": unique(verdicts, "verdicts"),
        "score": unique(scores, "scores"),
        "required_score": unique(required, "required_scores"),
        "tests": list(dict.fromkeys(tests)),
        "checker_versions": list(dict.fromkeys(versions)),
    }
    result["warnings"] = sorted(warnings)
    return result


def index_metadata(db, digest, raw):
    if db.execute(
            "SELECT 1 FROM spamassassin_metadata WHERE artifact_sha256=? AND index_version=?",
            (digest, INDEX_VERSION)).fetchone():
        return False
    data = extract_metadata(raw)
    db.execute("""
        INSERT INTO spamassassin_metadata
        (artifact_sha256,index_version,headers,header_count,verdict,score,required_score,
         tests,checker_versions,warnings)
        VALUES (?,?,?,?,?,?,?,?,?,?)
    """, (digest, INDEX_VERSION, json.dumps(data["headers"]), len(data["headers"]),
          data["verdict"], data["score"], data["required_score"], json.dumps(data["tests"]),
          json.dumps(data["checker_versions"]), json.dumps(data["warnings"])))
    return True


def index_file(db, digest, path):
    if db.execute(
            "SELECT 1 FROM spamassassin_metadata WHERE artifact_sha256=? AND index_version=?",
            (digest, INDEX_VERSION)).fetchone():
        return False
    with path.open("rb") as stream:
        prefix = stream.read(MAX_HEADER_BYTES + 1)
        hasher = hashlib.sha256(prefix)
        while chunk := stream.read(1024 * 1024):
            hasher.update(chunk)
    if hasher.hexdigest() != digest:
        raise ValueError("Metadata source integrity check failed")
    return index_metadata(db, digest, prefix)


def backfill(store):
    rows = store.db.execute("""
        SELECT sha256,size,0 AS derived FROM messages
        UNION ALL
        SELECT effective_sha256,MAX(size),1 FROM normalized_messages n
        WHERE effective_sha256!=source_sha256 AND NOT EXISTS (
            SELECT 1 FROM messages m WHERE m.sha256=n.effective_sha256)
        GROUP BY effective_sha256
        ORDER BY 1
    """).fetchall()
    counts = Counter(indexed=0, already_indexed=0)
    for offset in range(0, len(rows), 500):
        with store.db:
            for row in rows[offset:offset + 500]:
                path = (store.derived_path(row[0]) if row["derived"]
                        else store.message_path(row[0]))
                added = index_file(store.db, row[0], path)
                counts["indexed" if added else "already_indexed"] += 1
        if (offset + 500) % 5000 == 0:
            event("spamassassin_index_progress", processed=min(offset + 500, len(rows)),
                  total=len(rows))
    summary = store.db.execute("""
        SELECT COUNT(*) AS artifacts,COALESCE(SUM(header_count>0),0) AS artifacts_with_headers,
               COALESCE(SUM(header_count),0) AS header_observations
        FROM spamassassin_metadata WHERE index_version=?
    """, (INDEX_VERSION,)).fetchone()
    return {"index_version": INDEX_VERSION, **dict(counts), **dict(summary),
            "trust": "Unverified header observations, never human labels."}

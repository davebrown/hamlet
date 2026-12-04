"""Find development-only review candidates from explicit human label corrections.

Run with ``python -m hamlet.label_neighbors --help``. Discovery never writes
reviews, changes archived mail, contacts IMAP, or calls a model.
"""

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from email.utils import parseaddr
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata

from .grouping import MAX_RAW_BYTES
from .prompts import EXTRACTION_VERSION, render_email
from .acceptance import assert_not_reserved


VERSION = "corrected-label-neighbors-v1"
SAFE = ("unchanged", "unwrapped")
TIERS = {"strong_family": 2, "supported_family": 1, "exploratory": 0}
URL = re.compile(r"https?://[^\s<>\"']+", re.I)
EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+")
STOP = set("a an and are as at by for from in is it my of on or our re the to with you your".split())


def valid_sha(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def private_path(root, path):
    path = Path(path).expanduser().resolve()
    if not path.is_relative_to(root):
        raise ValueError("Manifest must be inside the private data root")
    return path


def file_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def connection(root):
    db = sqlite3.connect((Path(root).resolve() / "corpus.sqlite").as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        yield db
    finally:
        db.close()


def manifest_records(path):
    """Stream a top-level records array, including compact/non-pretty JSON."""
    decoder = json.JSONDecoder()
    with Path(path).open() as stream:
        buffer = ""

        def whitespace():
            nonlocal buffer
            while not buffer.strip():
                chunk = stream.read(65536)
                if not chunk:
                    raise ValueError("Incomplete split manifest")
                buffer += chunk
            buffer = buffer.lstrip()

        def consume(character):
            nonlocal buffer
            whitespace()
            if not buffer.startswith(character):
                raise ValueError("Invalid split manifest")
            buffer = buffer[1:]

        def value():
            nonlocal buffer
            whitespace()
            while True:
                try:
                    result, end = decoder.raw_decode(buffer)
                    buffer = buffer[end:]
                    return result
                except json.JSONDecodeError:
                    chunk = stream.read(65536)
                    if not chunk:
                        raise ValueError("Incomplete split manifest") from None
                    buffer += chunk

        consume("{")
        found = False
        while True:
            whitespace()
            if buffer.startswith("}"):
                consume("}")
                if not found or buffer.strip() or stream.read().strip():
                    raise ValueError("Invalid split manifest")
                return
            key = value()
            consume(":")
            if key == "records":
                if found:
                    raise ValueError("Duplicate records array")
                found = True
                consume("[")
                whitespace()
                if not buffer.startswith("]"):
                    while True:
                        row = value()
                        if not isinstance(row, dict):
                            raise ValueError("Invalid split record")
                        yield row
                        whitespace()
                        if buffer.startswith("]"):
                            break
                        consume(",")
                consume("]")
            else:
                value()
            whitespace()
            if not buffer.startswith("}"):
                consume(",")


def development_records(root, manifest, account):
    seen = set()
    for row in manifest_records(private_path(root, manifest)):
        if row.get("partition") != "development" or row.get("account") != account:
            continue
        if not valid_sha(row.get("sha256")) or not valid_sha(row.get("effective_sha256")):
            raise ValueError("Invalid development message identity")
        if row["sha256"] in seen:
            raise ValueError("Duplicate development message")
        seen.add(row["sha256"])
        if row.get("normalization_status") in SAFE:
            yield row


def folder_records(db, account):
    result = defaultdict(lambda: {"folders": set(), "labels": set()})
    for row in db.execute(
            "SELECT DISTINCT sha256,folder,provisional_label FROM entries WHERE account=?", (account,)):
        result[row["sha256"]]["folders"].add(row["folder"])
        if row["provisional_label"]:
            result[row["sha256"]]["labels"].add(row["provisional_label"])
    return result


def latest_reviews(db, account):
    return {row["sha256"]: dict(row) for row in db.execute("""
        SELECT * FROM active_reviews r WHERE account=? AND id=(
            SELECT MAX(r2.id) FROM active_reviews r2
            WHERE r2.account=r.account AND r2.sha256=r.sha256)
    """, (account,))}


def corrected_seeds(db, account, sources):
    folders = folder_records(db, account)
    return {sha: row for sha, row in latest_reviews(db, account).items()
            if sha in sources and row["label"] in ("ham", "spam")
            and len(folders[sha]["labels"]) == 1
            and folders[sha]["labels"] <= {"ham", "spam"}
            and row["label"] not in folders[sha]["labels"]}


def canonical(value):
    return "".join(char for char in unicodedata.normalize("NFKC", value or "").casefold()
                   if unicodedata.category(char) != "Cf")


def sender(value):
    name, address = parseaddr(value or "")
    address = canonical(address)
    local, _, domain = address.rpartition("@")
    return (address, local.split("+", 1)[0] + "@" + domain if domain else "",
            domain, " ".join(re.findall(r"\w+", canonical(name))))


def subject(value):
    value = re.sub(r"^(?:(?:re|fw|fwd)\s*:\s*|\[spam\]\s*)+", "", canonical(value))
    value = re.sub(r"\b(?:january|february|march|april|may|june|july|august|"
                   r"september|october|november|december)\b", "monthtoken", value)
    words = re.findall(r"\w+", re.sub(r"\b\d+\b", "numbertoken", value))
    return " ".join(words), frozenset(word for word in words if word not in STOP)


def similarity(left, right):
    return len(left & right) / len(left | right) if left and right else 0.0


def metadata(db, row):
    view = db.execute("""
        SELECT metadata FROM normalized_messages
        WHERE source_sha256=? AND effective_sha256=? LIMIT 1
    """, (row["sha256"], row["effective_sha256"])).fetchone()
    if view:
        return json.loads(view[0])
    if row["sha256"] == row["effective_sha256"]:
        view = db.execute("SELECT subject,sender,header_date FROM messages WHERE sha256=?",
                          (row["sha256"],)).fetchone()
        if view:
            return dict(view)
    raise ValueError("Missing metadata for frozen effective message")


def body(root, row):
    digest = row["effective_sha256"]
    directory = "messages" if digest == row["sha256"] else "derived"
    path = private_path(root, root / directory / digest[:2] / f"{digest}.eml")
    if path.stat().st_size > MAX_RAW_BYTES:
        raise ValueError("Message exceeds analysis safety limit")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Message integrity check failed")
    data = json.loads(render_email(raw, 100000))
    text = canonical(data["body"])
    words = re.findall(r"\w+", re.sub(r"\b\d+\b", "numbertoken",
                       EMAIL.sub("recipienttoken", URL.sub(" linktoken ", text))))
    features = frozenset(hashlib.blake2b(" ".join(words[i:i + 5]).encode(),
                                        digest_size=8).digest()
                         for i in range(max(0, len(words) - 4)))
    return {"features": features, "words": len(words),
            "boilerplate": ("click below to read this message in your browser" in text
                            and "remove your name from this list" in text),
            "list_id": _list_id(raw)}


def _list_id(raw):
    from email import policy
    from email.parser import BytesHeaderParser
    headers = BytesHeaderParser(policy=policy.compat32).parsebytes(
        re.split(rb"\r?\n\r?\n", raw[:1_000_000], maxsplit=1)[0] + b"\n\n")
    return " ".join(str(headers.get("List-Id", "")).split()).casefold()


def reasons(row, seed):
    result = []
    address, role, domain, name = row["_sender"]
    other, other_role, other_domain, other_name = seed["_sender"]
    # First-party correspondence and generic bounces are unsafe sender-wide anchors.
    generic = (other_role.split("@")[0] in ("mailer-daemon", "postmaster")
               or other in seed.get("_recipients", set()))
    if other and address == other and not generic:
        result.append("same_sender")
    elif other_role and role == other_role and not generic:
        result.append("same_sender_role")
    if other_domain and domain == other_domain and not generic:
        result.append("same_sender_domain")
    if other_name and name == other_name and len(name) >= 5 and not generic:
        result.append("same_display_name")
    if row["_subject"][0] and row["_subject"][0] == seed["_subject"][0]:
        result.append("same_normalized_subject")
    elif (len(row["_subject"][1] & seed["_subject"][1]) >= 3
          and similarity(row["_subject"][1], seed["_subject"][1]) >= .5):
        result.append("similar_subject")
    if row.get("content_identity") and row["content_identity"] == seed.get("content_identity"):
        result.append("same_content_identity")
    if set(row.get("group_ids") or []) & set(seed.get("group_ids") or []):
        result.append("same_frozen_family")
    return result


def discover(root, manifest, account, sources, *, limit=200, include_weak=False):
    """Return private evidence, never proposed reviews or automatically assigned labels."""
    if type(limit) is not int or limit < 1:
        raise ValueError("Candidate limit must be positive")
    sources = list(sources)
    if not sources or not all(valid_sha(source) for source in sources):
        raise ValueError("Supply corrected source message SHA256 identities")
    sources = set(sources)
    root = Path(root).expanduser().resolve()
    manifest = private_path(root, manifest)
    manifest_hash = file_hash(manifest)
    with connection(root) as db:
        db.execute("BEGIN")
        latest = latest_reviews(db, account)
        corrected = corrected_seeds(db, account, sources)
        folders = folder_records(db, account)
        rows = {}
        for record in development_records(root, manifest, account):
            key = record["sha256"]
            if key not in folders or len(folders[key]["labels"]) != 1:
                continue
            rows[key] = {key: record.get(key) for key in (
                "account", "sha256", "effective_sha256", "normalization_status",
                "content_identity", "group_ids")}
            rows[key]["component_id"] = record.get("component_id")
        assert_not_reserved(root, rows.values())
        for key, row in rows.items():
            meta = metadata(db, row)
            row.update(subject=meta.get("subject"), sender=meta.get("sender"),
                             _sender=sender(meta.get("sender")), _subject=subject(meta.get("subject")))
        seeds = {key: rows[key] for key in sorted(corrected) if key in rows}
        if not seeds:
            raise ValueError("No corrected, safely normalized development messages")
        # A mailbox that sends one seed but receives others is first-party for this set.
        from email import policy
        from email.parser import BytesHeaderParser
        from email.utils import getaddresses
        recipients = set()
        seed_bodies = {}
        for key, row in seeds.items():
            seed_bodies[key] = body(root, row)
            digest = row["effective_sha256"]
            directory = "messages" if digest == key else "derived"
            path = private_path(root, root / directory / digest[:2] / f"{digest}.eml")
            with path.open("rb") as stream:
                headers = BytesHeaderParser(policy=policy.compat32).parsebytes(stream.read(65536))
            recipients.update(canonical(address) for _, address in getaddresses(
                headers.get_all("To", []) + headers.get_all("Cc", [])))
        for seed in seeds.values():
            seed["_recipients"] = recipients
        candidates = []
        for key, row in rows.items():
            if key in latest or not folders[key]["folders"] & {"INBOX", "spam"}:
                continue
            matches = []
            data = None
            recorded = next(iter(folders[key]["labels"]))
            for seed_key, seed in seeds.items():
                if recorded == corrected[seed_key]["label"]:
                    continue
                evidence = reasons(row, seed)
                if not evidence:
                    continue
                if data is None:
                    data = body(root, row)
                other = seed_bodies[seed_key]
                score = similarity(data["features"], other["features"])
                enough_text = min(len(data["features"]), len(other["features"])) >= 20
                same_sender = bool({"same_sender", "same_sender_role"} & set(evidence))
                same_subject = bool({"same_normalized_subject", "similar_subject"} & set(evidence))
                same_list = bool(data["list_id"] and data["list_id"] == other["list_id"])
                strong = ("same_content_identity" in evidence
                          or (enough_text and score >= .85 and (same_sender or same_subject)))
                if data["boilerplate"] or other["boilerplate"]:
                    strong = False
                supported = (strong or (same_sender and (same_subject or same_list or score >= .25))
                             or (enough_text and score >= .65))
                matches.append({
                    "seed_sha256": seed_key, "seed_review_id": corrected[seed_key]["id"],
                    "evidence": evidence, "body_jaccard": round(score, 4), "same_list_id": same_list,
                    "boilerplate_only": data["boilerplate"] or other["boilerplate"],
                    "tier": "strong_family" if strong else "supported_family" if supported else "exploratory",
                })
            if matches:
                matches.sort(key=lambda m: (TIERS[m["tier"]], m["body_jaccard"], m["seed_sha256"]),
                             reverse=True)
                candidates.append({
                    **{k: row[k] for k in ("account", "sha256", "effective_sha256", "normalization_status")},
                    "tier": matches[0]["tier"], "matches": matches,
                })
        candidates.sort(key=lambda row: (-TIERS[row["tier"]], -row["matches"][0]["body_jaccard"],
                                         row["sha256"]))
        selected = [row for row in candidates if include_weak or row["tier"] != "exploratory"][:limit]
        parameters = {
            "version": VERSION, "manifest_sha256": manifest_hash, "account": account,
            "seed_reviews": {key: corrected[key]["id"] for key in seeds},
            "review_state_sha256": hashlib.sha256(json.dumps(
                sorted((key, row["id"], row["label"]) for key, row in latest.items())).encode()).hexdigest(),
            "implementation_sha256": file_hash(__file__), "limit": limit, "include_weak": include_weak,
            "extraction_version": EXTRACTION_VERSION,
            "renderer_sha256": file_hash(Path(__file__).with_name("prompts.py")),
            "html_extractor_sha256": file_hash(Path(__file__).with_name("grouping.py")),
        }
        report = {"parameters": parameters, "split_manifest_path": str(manifest),
                  "seed_count": len(seeds), "ignored_sources": sorted(sources - seeds.keys()),
                  "candidate_count": len(candidates), "selected_count": len(selected),
                  "tiers": dict(Counter(row["tier"] for row in candidates)),
                  "records": selected,
                  "limitations": [
                      "Candidates are not confirmed label errors. Each requires independent human review.",
                      "Only unreviewed development messages with unanimous recorded folder labels are selected.",
                      "Candidate folders are INBOX and spam; curated Junk/ham-sample can supply seeds.",
                      "No holdout content, network, model calls, mail moves or label propagation.",
                      "Sender claims, newsletter boilerplate and user consent can make family matches misleading.",
                      "Retrieval is heuristic, not exhaustive; bodies are bounded to 100,000 rendered characters.",
                  ]}
        if file_hash(manifest) != manifest_hash:
            raise ValueError("Split manifest changed during discovery")
        return report


def write_report(root, report):
    encoded = json.dumps(report, sort_keys=True, indent=2) + "\n"
    digest = hashlib.sha256(encoded.encode()).hexdigest()
    directory = Path(root).expanduser().resolve() / "runs" / f"label-neighbors-{digest}"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = private_path(Path(root).expanduser().resolve(), directory)
    path = directory / "report.json"
    if path.exists():
        if path.is_symlink() or path.read_text() != encoded:
            raise ValueError("Existing neighbor report differs")
        return path
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("~/hamlet-data").expanduser())
    parser.add_argument("--split-manifest", type=Path, required=True)
    parser.add_argument("--account", required=True)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--seed-queue", help="Existing review queue containing manually corrected messages")
    selection.add_argument("--seed-file", type=Path, help="Private JSON array of corrected source SHA256s")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--include-weak", action="store_true", help="Also select sender/subject-only relatives")
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        if args.seed_file:
            sources = json.loads(private_path(args.data_root.expanduser().resolve(), args.seed_file).read_text())
            if not isinstance(sources, list):
                raise ValueError("Seed file must contain an array")
        else:
            with connection(args.data_root) as db:
                sources = [row[0] for row in db.execute("""
                    SELECT i.sha256 FROM review_ui_items i JOIN review_ui_queues q ON q.id=i.queue_id
                    WHERE q.id=? AND q.account=?
                """, (args.seed_queue, args.account))]
        report = discover(args.data_root, args.split_manifest, args.account, sources,
                          limit=args.limit, include_weak=args.include_weak)
        path = write_report(args.data_root, report)
        print(json.dumps({"report": str(path), "seed_count": report["seed_count"],
                          "selected_count": report["selected_count"], "tiers": report["tiers"]}, indent=2))
        return 0
    except (ValueError, OSError, sqlite3.Error):
        parser.exit(1, "Neighbor discovery failed. Check private paths, corrected reviews and frozen split.\n")


if __name__ == "__main__":
    raise SystemExit(main())

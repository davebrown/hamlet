import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
import sqlite3

from ..store import Store
from .viewer import MAX_BYTES, review_body


class Conflict(ValueError):
    pass


def _read_json(path, root):
    path = Path(path).expanduser().resolve()
    if not path.is_relative_to(root):
        raise ValueError("Review manifests must be inside the private data root")
    return json.loads(path.read_text())


def _sha(value):
    return isinstance(value, str) and len(value) == 64 and all(
        char in "0123456789abcdef" for char in value)


class ReviewApp:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        if not (self.root / "corpus.sqlite").is_file():
            raise ValueError("Existing private corpus.sqlite is required")
        with_store = Store(self.root)
        try:
            with_store.db.executescript("""
                CREATE TABLE IF NOT EXISTS review_ui_queues (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
                    account TEXT NOT NULL, parameters TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS review_ui_items (
                    queue_id TEXT NOT NULL REFERENCES review_ui_queues(id),
                    position INTEGER NOT NULL,
                    sha256 TEXT NOT NULL REFERENCES messages(sha256),
                    effective_sha256 TEXT NOT NULL,
                    normalization_status TEXT NOT NULL,
                    body_opened INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(queue_id,position), UNIQUE(queue_id,sha256)
                );
                CREATE TABLE IF NOT EXISTS review_ui_decisions (
                    review_id INTEGER PRIMARY KEY REFERENCES reviews(id),
                    queue_id TEXT NOT NULL, position INTEGER NOT NULL,
                    FOREIGN KEY(queue_id,position)
                        REFERENCES review_ui_items(queue_id,position)
                );
            """)
        finally:
            with_store.close()

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.root / "corpus.sqlite", timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def account(self, selected=None):
        with self.connection() as db:
            accounts = [row[0] for row in db.execute(
                "SELECT DISTINCT account FROM entries ORDER BY account")]
        if selected in accounts:
            return selected
        if selected is None and len(accounts) == 1:
            return accounts[0]
        raise ValueError("Select one existing account using --account")

    def add_queue(self, name, kind, account, samples, parameters):
        identity = {"kind": kind, "account": account, **parameters}
        encoded = json.dumps(identity, sort_keys=True)
        queue_id = hashlib.sha256(encoded.encode()).hexdigest()
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM review_ui_queues WHERE id=?", (queue_id,)).fetchone():
                return queue_id
            reviewed = {row[0] for row in db.execute(
                "SELECT DISTINCT sha256 FROM active_reviews WHERE account=?", (account,))}
            known = {row[0] for row in db.execute(
                "SELECT DISTINCT sha256 FROM entries WHERE account=?", (account,))}
            eligible = []
            seen = set()
            for sample in samples:
                source, effective = sample["sha256"], sample["effective_sha256"]
                if sample["account"] != account or source in seen:
                    continue
                if kind == "unsure":
                    previous = self._latest(db, account, source)
                    if (previous is None or previous["label"] != "unsure"
                            or previous["id"] != parameters["review_ids"].get(source)):
                        continue
                elif source in reviewed:
                    continue
                if not _sha(source) or not _sha(effective) or source not in known:
                    raise ValueError("Queue refers to an unknown corpus message")
                if sample.get("normalization_status") not in ("unchanged", "unwrapped"):
                    continue
                seen.add(source)
                eligible.append(sample)
            if kind == "random":
                seed = parameters["seed"]
                eligible.sort(key=lambda row: hashlib.sha256(
                    f'{seed}:{row["sha256"]}'.encode()).digest())
                population = len(eligible)
                eligible = eligible[:parameters["limit"]]
            else:
                population = len(eligible)
            db.execute("INSERT INTO review_ui_queues(id,name,kind,account,parameters) VALUES (?,?,?,?,?)",
                       (queue_id, name, kind, account,
                        json.dumps({**identity, "eligible_population": population})))
            db.executemany("INSERT INTO review_ui_items "
                           "(queue_id,position,sha256,effective_sha256,normalization_status) "
                           "VALUES (?,?,?,?,?)", [
                               (queue_id, i, row["sha256"], row["effective_sha256"],
                                row["normalization_status"]) for i, row in enumerate(eligible)])
        return queue_id

    def review_unsure(self, queue_id):
        if not _sha(queue_id):
            raise ValueError("Invalid review queue")
        with self.connection() as db:
            queue = db.execute(
                "SELECT account FROM review_ui_queues WHERE id=?", (queue_id,)).fetchone()
            if queue is None:
                raise ValueError("Unknown review queue")
            rows = db.execute("""
                SELECT i.sha256,i.effective_sha256,i.normalization_status,r.id AS review_id
                FROM review_ui_items i JOIN review_ui_queues q ON q.id=i.queue_id
                JOIN active_reviews r ON r.id=(
                    SELECT MAX(r2.id) FROM active_reviews r2
                    WHERE r2.account=q.account AND r2.sha256=i.sha256)
                WHERE q.account=? AND r.label='unsure'
                ORDER BY q.created_at,q.id,i.position
            """, (queue["account"],)).fetchall()
        if not rows:
            return queue_id
        samples = []
        review_ids = {}
        for row in rows:
            if row["sha256"] in review_ids:
                continue
            samples.append({**dict(row), "account": queue["account"]})
            review_ids[row["sha256"]] = row["review_id"]
        return self.add_queue("Unsure re-review", "unsure", queue["account"], samples,
                              {"review_ids": review_ids})

    def prepare(self, benchmark=None, *, account=None, limit=1000, seed="audit-pilot-1"):
        if limit <= 0:
            raise ValueError("Random sample limit must be positive")
        account = self.account(account)
        progress_path = self.root / "runs" / "hosted-progress.json"
        progress = _read_json(progress_path, self.root) if progress_path.exists() else {}
        states = progress.get("models", {})
        reports = []
        for state in states.values():
            run_id = state.get("run_id")
            if not _sha(run_id):
                raise ValueError("Invalid hosted run identity")
            report = _read_json(self.root / "runs" / f"hosted-{run_id}" / "report.json", self.root)
            if report.get("complete"):
                reports.append(report)
        hashes = {report["parameters"]["manifest_sha256"] for report in reports}
        if benchmark is None:
            candidates = [path for path in sorted((self.root / "runs").glob("split-*/benchmark-*.json"))
                          if hashlib.sha256(path.read_bytes()).hexdigest() in hashes]
            if len(candidates) != 1:
                raise ValueError("Supply --benchmark with one existing benchmark manifest")
            benchmark = candidates[0]
        manifest = _read_json(benchmark, self.root)
        manifest_hash = hashlib.sha256(Path(benchmark).expanduser().resolve().read_bytes()).hexdigest()
        samples = manifest["records"]
        misses = set()
        run_ids = []
        for report in reports:
            if report["parameters"]["manifest_sha256"] != manifest_hash:
                continue
            run_id = report["run_id"]
            directory = self.root / "runs" / f"hosted-{run_id}"
            rows = sorted(directory.glob("row-*.json"))
            if len(rows) != len(samples):
                raise ValueError("Incomplete hosted journal")
            for index, (path, sample) in enumerate(zip(rows, samples)):
                row = _read_json(path, self.root)
                if (path.name, row["index"], row["run_id"], row["sha256"],
                        row["effective_sha256"], row["expected"]) != (
                        f"row-{index:04d}.json", index, run_id, sample["sha256"],
                        sample["effective_sha256"], sample["label"]):
                    raise ValueError("Hosted journal does not match the benchmark")
                if row["predicted"] != sample["label"]:
                    misses.add(index)
            run_ids.append(run_id)
        if run_ids:
            self.add_queue("Hosted disagreements", "disagreements", account,
                           [samples[i] for i in sorted(misses)],
                           {"manifest": manifest_hash, "runs": sorted(run_ids)})
        split = _read_json(manifest["split_manifest_path"], self.root)
        development = [row for row in split["records"] if row["partition"] == "development"]
        self.add_queue("Random development audit", "random", account, development,
                       {"manifest": hashlib.sha256(json.dumps(
                           development, sort_keys=True).encode()).hexdigest(),
                        "seed": seed, "limit": limit})

    @staticmethod
    def _latest(db, account, source):
        return db.execute(
            "SELECT * FROM active_reviews WHERE account=? AND sha256=? ORDER BY id DESC LIMIT 1",
            (account, source)).fetchone()

    @staticmethod
    def _item(db, queue_id, position):
        row = db.execute("""
            SELECT i.*,q.account,q.kind,q.parameters FROM review_ui_items i
            JOIN review_ui_queues q ON q.id=i.queue_id
            WHERE i.queue_id=? AND i.position=?
        """, (queue_id, position)).fetchone()
        if row is None:
            raise ValueError("Unknown review item")
        return row

    def state(self, queue_id=None):
        with self.connection() as db:
            queues = []
            selected = None
            unsure_sources = set()
            for queue in db.execute("""
                SELECT * FROM review_ui_queues
                ORDER BY CASE kind WHEN 'disagreements' THEN 0 ELSE 1 END,created_at,id
            """):
                items = [dict(row) for row in db.execute("""
                    SELECT i.position,i.sha256,r.label,r.id AS review_id FROM review_ui_items i
                    LEFT JOIN active_reviews r ON r.id=(
                        SELECT MAX(r2.id) FROM active_reviews r2
                        WHERE r2.account=? AND r2.sha256=i.sha256)
                    WHERE i.queue_id=? ORDER BY i.position
                """, (queue["account"], queue["id"]))]
                baseline = (json.loads(queue["parameters"])["review_ids"]
                            if queue["kind"] == "unsure" else {})
                for row in items:
                    row["pending"] = (row["review_id"] is None
                                      or (queue["kind"] == "unsure"
                                          and row["review_id"] == baseline[row["sha256"]]))
                    if row["label"] == "unsure":
                        unsure_sources.add((queue["account"], row["sha256"]))
                counts = {label: sum(row["label"] == label and not row["pending"] for row in items)
                          for label in ("ham", "spam", "unsure")}
                entry = {"id": queue["id"], "name": queue["name"], "kind": queue["kind"],
                         "total": len(items), "done": sum(counts.values()), "counts": counts}
                queues.append(entry)
                if queue["id"] == queue_id or (queue_id is None and selected is None):
                    selected = (queue, items)
            if selected is None:
                raise ValueError("Unknown review queue")
            queue, items = selected
            next_item = next((row for row in items if row["pending"]), None)
            undo = db.execute("""
                SELECT d.review_id FROM review_ui_decisions d
                JOIN active_reviews r ON r.id=d.review_id
                WHERE d.queue_id=? AND d.review_id=(
                    SELECT MAX(r2.id) FROM active_reviews r2
                    WHERE r2.account=r.account AND r2.sha256=r.sha256)
                ORDER BY d.review_id DESC LIMIT 1
            """, (queue["id"],)).fetchone()
            current = None
            if next_item:
                item = self._item(db, queue["id"], next_item["position"])
                view = db.execute("""
                    SELECT metadata FROM normalized_messages
                    WHERE source_sha256=? AND effective_sha256=? ORDER BY rowid DESC LIMIT 1
                """, (item["sha256"], item["effective_sha256"])).fetchone()
                if view:
                    metadata = json.loads(view[0])
                else:
                    metadata = dict(db.execute(
                        "SELECT subject,sender,header_date FROM messages WHERE sha256=?",
                        (item["sha256"],)).fetchone())
                current = {"position": item["position"],
                           "expected_review_id": next_item["review_id"],
                           "subject": metadata.get("subject") or "(No subject)",
                           "sender": metadata.get("sender") or "(No sender)",
                           "date": metadata.get("header_date") or "(No date)"}
            return {"queues": queues, "selected": queue["id"], "current": current,
                    "unsure_count": sum(account == queue["account"] for account, _ in unsure_sources),
                    "undo_review_id": undo[0] if undo else None}

    def body(self, queue_id, position):
        with self.connection() as db:
            item = self._item(db, queue_id, position)
            digest = item["effective_sha256"]
            folder = "messages" if digest == item["sha256"] else "derived"
            path = (self.root / folder / digest[:2] / f"{digest}.eml").resolve()
            if not path.is_relative_to(self.root) or path.stat().st_size > MAX_BYTES:
                raise ValueError("Message is outside viewer safety limits")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("Message integrity check failed")
            result = review_body(raw)
            db.execute("UPDATE review_ui_items SET body_opened=1 WHERE queue_id=? AND position=?",
                       (queue_id, position))
            return result

    def decide(self, queue_id, position, label, note="", expected_review_id=None):
        if label not in ("ham", "spam", "unsure") or not isinstance(note, str) or len(note) > 2000:
            raise ValueError("Invalid review decision")
        if expected_review_id is not None and type(expected_review_id) is not int:
            raise ValueError("Invalid expected review")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            item = self._item(db, queue_id, position)
            previous = self._latest(db, item["account"], item["sha256"])
            if (previous["id"] if previous else None) != expected_review_id:
                raise Conflict("This message was reviewed elsewhere; refresh before continuing.")
            if previous is not None:
                baseline = json.loads(item["parameters"]).get("review_ids", {})
                if (item["kind"] != "unsure" or previous["label"] != "unsure"
                        or previous["id"] != baseline.get(item["sha256"])):
                    raise Conflict("Only pending unsure reviews can be superseded here.")
            provenance = {"source": "local-review-ui", "queue_id": queue_id,
                          "body_opened": bool(item["body_opened"]), "note": note}
            if previous is not None:
                provenance["supersedes_review_id"] = previous["id"]
            review_id = db.execute(
                "INSERT INTO reviews(account,sha256,label,note) VALUES (?,?,?,?)",
                (item["account"], item["sha256"], label, json.dumps(provenance))).lastrowid
            db.execute("INSERT INTO review_ui_decisions VALUES (?,?,?)",
                       (review_id, queue_id, position))

    def undo(self, queue_id, review_id):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""
                SELECT r.* FROM review_ui_decisions d
                JOIN active_reviews r ON r.id=d.review_id
                WHERE d.queue_id=? AND r.id=?
            """, (queue_id, review_id)).fetchone()
            if row is None or self._latest(db, row["account"], row["sha256"])["id"] != review_id:
                raise Conflict("That decision can no longer be undone; refresh before continuing.")
            db.execute("INSERT INTO review_retractions(review_id,reason) VALUES (?,?)",
                       (review_id, "Undo in local review UI"))

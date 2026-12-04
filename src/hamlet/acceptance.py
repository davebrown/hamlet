"""Administrative reservation of unseen test components; never opens email files."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile


KIND = "blind-acceptance-reservation-v1"
REGISTRY = "acceptance-reservation.json"


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def private_path(root, path):
    path = Path(path).expanduser().resolve()
    if not path.is_relative_to(root):
        raise ValueError("Artifact must be inside the private data root")
    return path


def freeze_bytes(path, data):
    """Write once, atomically, retaining private permissions and identical retries."""
    path = Path(path)
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if path.exists():
        if path.is_symlink() or path.read_bytes() != data:
            raise ValueError("Existing frozen artifact differs")
        return path
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # A hard link publishes a complete file without replacing a concurrent writer.
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != data:
                raise ValueError("Existing frozen artifact differs") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


def freeze_json(path, value):
    return freeze_bytes(path, encoded(value))


def load_reservation(root):
    root = Path(root).expanduser().resolve()
    registry = private_path(root, root / REGISTRY)
    if not registry.exists():
        return None
    pointer = json.loads(registry.read_bytes())
    path = private_path(root, root / pointer["manifest_path"])
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != pointer["manifest_sha256"]:
        raise ValueError("Acceptance reservation integrity failure")
    result = json.loads(data)
    if result.get("kind") != KIND or not result.get("records"):
        raise ValueError("Invalid acceptance reservation")
    return result


def assert_not_reserved(root, samples):
    reservation = load_reservation(root)
    if reservation is None:
        return
    sources, effective, identities, components, groups = (set() for _ in range(5))
    for row in reservation["records"]:
        sources.add(row["sha256"])
        effective.add(row["effective_sha256"])
        identities.add(row["content_identity"])
        components.add(row["component_id"])
        groups.update(row.get("group_ids", []))
    for row in samples:
        if (row.get("sha256") in sources or row.get("source_sha256") in sources
                or row.get("effective_sha256") in effective
                or row.get("content_identity") in identities
                or row.get("component_id") in components or row.get("group_id") in components
                or groups.intersection(row.get("group_ids") or [])):
            raise ValueError("Reserved acceptance mail cannot enter development review or evaluation")


def reserve(root, split_manifest, label_snapshot):
    from .label_neighbors import connection, manifest_records, valid_sha

    root = Path(root).expanduser().resolve()
    split_manifest = private_path(root, split_manifest)
    label_snapshot = private_path(root, label_snapshot)
    split_data = split_manifest.read_bytes()
    split_hash = hashlib.sha256(split_data).hexdigest()
    del split_data
    snapshot_bytes = label_snapshot.read_bytes()
    snapshot = json.loads(snapshot_bytes)
    if snapshot.get("kind") != "human-label-audit":
        raise ValueError("A frozen human-label snapshot is required")
    snapshot_hash = hashlib.sha256(snapshot_bytes).hexdigest()
    with connection(root) as db:
        db.execute("BEGIN")
        reviews = [dict(row) for row in db.execute("SELECT * FROM reviews ORDER BY id")]
        if reviews != snapshot["review_history"]:
            raise ValueError("Review history differs from the frozen label snapshot")
        seen = {row["sha256"] for row in reviews}
        has_queues = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='review_ui_items'").fetchone()
        if has_queues:
            seen.update(row[0] for row in db.execute("SELECT DISTINCT sha256 FROM review_ui_items"))
    known_manifests = {}
    for path in sorted((root / "runs").glob("split-*/benchmark-*.json")):
        path = private_path(root, path)
        data = path.read_bytes()
        known_manifests[hashlib.sha256(data).hexdigest()] = (path, json.loads(data))
    exposure_files = {}
    referenced = set()
    for prefix in ("eval-*", "hosted-*"):
        for directory in sorted((root / "runs").glob(prefix)):
            if not directory.is_dir():
                continue
            paths = [path for path in (directory / "parameters.json", directory / "report.json")
                     if path.is_file()]
            if not paths:
                raise ValueError("Prior evaluation has unresolved exposure provenance")
            for path in paths:
                path = private_path(root, path)
                data = path.read_bytes()
                value = json.loads(data)
                parameters = value.get("parameters", value)
                manifest_hash = parameters.get("manifest_sha256")
                if manifest_hash not in known_manifests:
                    raise ValueError("Prior evaluation refers to an unknown manifest")
                referenced.add(manifest_hash)
                exposure_files[str(path.relative_to(root))] = hashlib.sha256(data).hexdigest()
    for manifest_hash in sorted(referenced):
        path, manifest = known_manifests[manifest_hash]
        exposure_files[str(path.relative_to(root))] = manifest_hash
        seen.update(row["sha256"] for row in manifest["records"])
    records = [{key: row.get(key) for key in (
        "account", "sha256", "effective_sha256", "content_identity", "component_id",
        "group_ids", "normalization_status", "partition", "label",
    )} for row in manifest_records(split_manifest)]
    components, effective, identities = set(), set(), set()
    covered = set()
    for row in records:
        if row["sha256"] in seen:
            covered.add(row["sha256"])
            components.add(row["component_id"])
            effective.add(row["effective_sha256"])
            identities.add(row["content_identity"])
    # Excluded normalization records cannot contribute eligible test mail, but a
    # previously seen source absent from records must still be accounted for.
    missing = seen - covered
    if missing:
        raise ValueError("Exposure inventory includes sources absent from the frozen split")
    selected = []
    for row in records:
        if (row["partition"] != "test" or row["normalization_status"] not in ("unchanged", "unwrapped")
                or row["component_id"] in components or row["effective_sha256"] in effective
                or row["content_identity"] in identities):
            continue
        if not all(valid_sha(row.get(key)) for key in
                   ("sha256", "effective_sha256", "content_identity", "component_id")):
            raise ValueError("Invalid acceptance message identity")
        selected.append({
            **{key: row[key] for key in ("account", "sha256", "effective_sha256",
                                         "content_identity", "component_id", "normalization_status")},
            "group_ids": row.get("group_ids") or [],
            "partition": "acceptance-reserved", "provisional_label": row["label"],
            "label_status": "not-human-verified",
        })
    if not selected:
        raise ValueError("No unseen test components remain")
    selected.sort(key=lambda row: (row["account"], row["sha256"]))
    value = {
        "kind": KIND, "split_manifest_sha256": split_hash,
        "split_manifest_path": str(split_manifest.relative_to(root)),
        "label_snapshot_sha256": snapshot_hash,
        "exposure_files": exposure_files, "exposed_sources": sorted(seen),
        "selection_policy": "All safe test components excluding all known reviewed/queued/evaluated families.",
        "records": selected,
        "summary": {
            "reserved_sources": len(selected),
            "reserved_components": len({row["component_id"] for row in selected}),
            "provisional_labels": dict(Counter(row["provisional_label"] for row in selected)),
        },
        "limitations": [
            "Reservation is administrative; no email headers, bodies, attachments or links were opened.",
            "Folder labels remain provisional; no acceptance scores or release claims are possible yet.",
            "Final sampling, blinded human labels, critical-mail cases and a fixed run protocol remain required.",
            "Temporal/source representativeness and dependence beyond frozen grouping remain unproven.",
        ],
    }
    if hashlib.sha256(split_manifest.read_bytes()).hexdigest() != split_hash:
        raise ValueError("Split manifest changed during reservation")
    if label_snapshot.read_bytes() != snapshot_bytes:
        raise ValueError("Label snapshot changed during reservation")
    for relative, expected in exposure_files.items():
        if hashlib.sha256((root / relative).read_bytes()).hexdigest() != expected:
            raise ValueError("Exposure provenance changed during reservation")
    reservation_id = digest(value)
    path = private_path(root, root / "runs" / f"acceptance-{reservation_id}" / "manifest.json")
    pointer = {"manifest_path": str(path.relative_to(root)), "manifest_sha256": reservation_id}
    existing = private_path(root, root / REGISTRY)
    if existing.exists() and json.loads(existing.read_bytes()) != pointer:
        raise ValueError("An acceptance reservation already exists; it cannot be silently replaced")
    freeze_json(path, value)
    freeze_json(existing, pointer)
    assert load_reservation(root) == value
    return {"reservation_id": reservation_id, "manifest_path": str(path), **value["summary"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("~/hamlet-data").expanduser())
    parser.add_argument("--split-manifest", type=Path, required=True)
    parser.add_argument("--label-snapshot", type=Path, required=True)
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        print(json.dumps(reserve(args.data_root, args.split_manifest, args.label_snapshot), indent=2))
        return 0
    except (ValueError, KeyError, OSError, sqlite3.Error):
        parser.exit(1, "Acceptance reservation failed. Check frozen inputs and prior exposure provenance.\n")


if __name__ == "__main__":
    raise SystemExit(main())

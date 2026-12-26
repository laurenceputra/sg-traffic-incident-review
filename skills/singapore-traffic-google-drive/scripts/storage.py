"""Local plans and offline verification of an authenticated Drive connector exchange.

Neither this module nor a plan contains credentials. The caller is responsible
for the authenticated listing, download, conditional updates and writer lock.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


PLAN = "traffic_sync_plan.json"
SCHEMA = 4
REPORT = "driving_violations_report.txt"
AUDITS = ("parking_review_audit.tsv", "parking_audit.tsv")
RECORDS = (REPORT, "candidates.tsv", "review_manifest.tsv", *AUDITS, "review_events.tsv")
DRIVE_KEYS = ("source_folder_id", "folder_id", "asset_folder_id", "writer_doc_id")


def _load(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or linked {path.name}")
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object in {path.name}")
    return payload


def config(root):
    path = Path(root) / "storage.json"
    if not path.exists() and not path.is_symlink():
        return {"backend": "local"}
    cfg = _load(path)
    if cfg == {"backend": "local"}:
        return cfg
    if cfg.get("backend") != "drive" or set(cfg) != {"backend", *DRIVE_KEYS}:
        raise ValueError("Use the documented storage.json fields, without credentials")
    ids = [cfg[key] for key in DRIVE_KEYS]
    if (not all(isinstance(i, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", i) for i in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("Provide four distinct Drive IDs in storage.json")
    return cfg


def matches_parent(item, wanted):
    fields = [item[k] for k in ("parent_ids", "parents") if k in item]
    return bool(fields) and all(v == [wanted] for v in fields)


def check_source(root, item):
    cfg = config(root)
    if cfg["backend"] == "drive" and (
            not isinstance(item.get("id"), str) or not item["id"].strip()
            or not matches_parent(item, cfg["source_folder_id"]) or item.get("trashed")):
        raise ValueError("Source inventory requires an ID and the configured source parent")


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def matches_sha256(item, expected):
    """Check all supplied Drive hashes. Avoid reading staged clips for size-only listings."""
    hashes = [item[k] for k in ("sha256_checksum", "sha256Checksum") if item.get(k) is not None]
    if not hashes:
        return True
    digest = _digest(expected) if isinstance(expected, Path) else expected
    return all(isinstance(value, str) and value.lower() == digest for value in hashes)


def _records(root):
    names = [n for n in RECORDS if (root / n).exists() or (root / n).is_symlink()]
    if all(n in names for n in AUDITS):
        raise ValueError("Ambiguous parking audit names. Reconcile before publication")
    return names


def _safe_name(name, group):
    if group == "records":
        return name in RECORDS
    return (isinstance(name, str) and len(name) < 50
            and bool(re.fullmatch(r"[a-zA-Z0-9_]+\.(?:mp4|jpg|md)", name))
            and not re.fullmatch(r"\d{8}_\d{6}_[NE][FR]\.mp4", name, re.I))


def _entry(root, name, op, group, parent):
    if not _safe_name(name, group) or op not in ("create", "reuse", "verify", "upsert"):
        raise ValueError(f"Invalid publication entry: {name}")
    path = root / name
    if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
        raise ValueError(f"Missing, empty or linked publication file: {name}")
    return {"name": name, "operation": op, "bytes": path.stat().st_size,
            "sha256": _digest(path), "parent_folder_id": parent, "state": "pending"}


def write_json(path, data):
    """Replace exactly one private adapter file, preserving prior bytes on failure."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Invalid target {path.name}")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False, prefix=".sync-") as stream:
        temp = Path(stream.name)
        try:
            json.dump(data, stream, indent=2)
            stream.write("\n")
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _report_assets(root, current):
    """Read references only; other sets' originals need not be staged."""
    referenced = set()
    path = root / REPORT
    if not path.is_file() or path.is_symlink():
        raise ValueError("Cannot reconcile pending evidence without the merged report")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream, delimiter="\t")
        fields = rows.fieldnames or []
        if len(fields) != len(set(fields)) or not {"filenames", "screenshot name"}.issubset(fields):
            raise ValueError("Cannot reconcile pending evidence: invalid merged report header")
        for row in rows:
            if None in row or None in row.values():
                raise ValueError("Cannot reconcile pending evidence: incomplete merged report row")
            videos = [name.strip() for name in row["filenames"].split(";") if name.strip()]
            photos = [name.strip() for name in row["screenshot name"].split(";") if name.strip()]
            for group, suffix in ((videos, ".mp4"), (photos, ".jpg")):
                if not group or any(not n.endswith(suffix) or not _safe_name(n, "assets") for n in group):
                    raise ValueError("Cannot reconcile pending evidence: invalid merged report filename")
                referenced.update(group)
            # Speed notes use the first photo's basename and aren't listed in
            # the TSV. Within the validated scope the handoff is authoritative.
            if photos[0] not in current:
                referenced.add(photos[0][:-4] + ".md")
    return referenced


def save_sync_plan(root, touched, report_changed, *, reviewed=None):
    """Snapshot every current record, even when only its contents changed."""
    root = Path(root)
    cfg = config(root)
    names = _records(root)

    def checked_entry(name, action, group, parent):
        entry = _entry(root, name, action, group, cfg.get(parent))
        if reviewed is not None:
            # Check the exact bytes used for the transfer plan, hashing each file once.
            if name not in reviewed or any(entry[k] != reviewed[name][k] for k in ("bytes", "sha256")):
                raise ValueError("Changed local output: " + name)
        return entry

    assets = [checked_entry(name, action, "assets", "asset_folder_id") for name, action in touched]
    if len({a["name"] for a in assets}) != len(assets):
        raise ValueError("Duplicate asset in sync plan")
    # Carry pending evidence still referenced by the merged report. Only a
    # validated evidence handoff can supersede earlier transfer obligations.
    if cfg["backend"] == "drive" and (root / PLAN).is_file():
        previous = _load(root / PLAN)
        if (previous.get("schema_version") != SCHEMA or previous.get("commit_required") is not True
                or any(previous.get(key) != value for key, value in cfg.items())):
            raise ValueError("Reconcile pending writes before changing destination or plan version")
        current = {a["name"] for a in assets}
        previous_report = next((r for r in previous["records"] if r["name"] == REPORT), None)
        referenced = None
        if reviewed is not None and previous["assets"]:
            if current:
                referenced = _report_assets(root, current)
                if not {n for n in current if not n.endswith(".md")}.issubset(referenced):
                    raise ValueError("Cannot reconcile pending evidence: current evidence missing from report")
            elif (previous_report is None or REPORT not in reviewed or any(
                    previous_report[k] != reviewed[REPORT][k] for k in ("bytes", "sha256"))):
                raise ValueError("Report changed since pending plan. Revalidate affected evidence before planning")
        prior = set()
        for entry in previous["assets"]:
            name = entry["name"]
            if (not _safe_name(name, "assets") or name in prior
                    or set(entry) != {"name", "operation", "bytes", "sha256", "parent_folder_id", "state"}
                    or entry["operation"] not in ("create", "reuse", "upsert")
                    or type(entry["bytes"]) is not int or entry["bytes"] <= 0
                    or not isinstance(entry["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", entry["sha256"])
                    or entry["parent_folder_id"] != cfg["asset_folder_id"] or entry["state"] != "pending"):
                raise ValueError("Invalid or duplicate earlier pending asset")
            prior.add(name)
            if name not in current and (referenced is None or name in referenced):
                if _entry(root, name, entry["operation"], "assets", cfg["asset_folder_id"]) != entry:
                    raise ValueError("Earlier pending evidence changed. Reconcile before continuing")
                assets.append(entry)
        if previous_report is not None and previous_report["operation"] == "upsert":
            report_changed = True
    records = [checked_entry(name, "verify" if name == REPORT and not report_changed
                             else "upsert", "records", "folder_id") for name in names]
    if not records:
        raise ValueError("No canonical records to plan")
    plan = {"schema_version": SCHEMA, **cfg, "commit_required": cfg["backend"] == "drive",
            "assets": assets, "records": records}
    write_json(root / PLAN, plan)
    return plan


def _check_plan(root, expected):
    cfg = config(root)
    if cfg["backend"] != "drive":
        raise ValueError("Drive verification requires a configured Drive workspace")
    plan = _load(root / PLAN)
    if (plan.get("schema_version") != SCHEMA or plan.get("commit_required") is not True
            or any(plan.get(key) != value for key, value in cfg.items())):
        raise ValueError("Wrong plan version or destination. Reconcile and regenerate the plan")
    by_name = {}
    for group, parent in (("records", cfg["folder_id"]), ("assets", cfg["asset_folder_id"])):
        if not isinstance(plan.get(group), list):
            raise ValueError(f"Missing plan group: {group}")
        for entry in plan[group]:
            if not isinstance(entry, dict) or not _safe_name(entry.get("name"), group):
                raise ValueError("Invalid sync-plan filename")
            name = entry["name"]
            if name in by_name or entry != _entry(root, name, entry.get("operation"), group, parent):
                raise ValueError(f"Duplicate, changed or misdirected planned file: {name}")
            by_name[name] = entry
    names = set(_records(root))
    if not names or not names.issubset(by_name) or not set(expected).issubset(by_name):
        raise ValueError("Incomplete plan for this workspace or validation scope")
    return by_name


def _state(entry, matches, ids, root, readback, generated):
    if not matches:
        return "missing"
    if len(matches) > 1:
        return "duplicate"
    item = matches[0]
    uid = item.get("id")
    if not isinstance(uid, str) or not uid.strip() or ids[uid] != 1 or item.get("trashed"):
        return "invalid_id"
    if not matches_parent(item, entry["parent_folder_id"]):
        return "wrong_parent"
    if str(item.get("size")) != str(entry["bytes"]) or not matches_sha256(item, entry["sha256"]):
        return "mismatch"
    name = entry["name"]
    if not readback or not (readback / name).is_file():
        return "pending_verification"
    actual = readback / name
    if (readback.is_symlink() or actual.is_symlink() or actual.samefile(root / name)
            or actual.stat().st_nlink != 1 or actual.stat().st_ctime_ns < generated):
        return "stale_or_linked"
    if actual.stat().st_size != entry["bytes"] or _digest(actual) != entry["sha256"]:
        return "mismatch"
    return "verified"


def inventory(index, generated=0):
    """Read a complete, combined listing and count aliases before using file IDs."""
    inventory = _load(index)
    if not isinstance(inventory.get("files"), list):
        raise ValueError("Drive inventory needs a files array")
    if (index.stat().st_ctime_ns < generated or inventory.get("next_page_token")
            or inventory.get("nextPageToken") or inventory.get("incompleteSearch")
            or inventory.get("incomplete_search")):
        raise ValueError("Refresh the complete paginated Drive inventory after staging")
    grouped, ids = defaultdict(list), Counter()
    for item in inventory["files"]:
        if not isinstance(item, dict):
            raise ValueError("Invalid inventory item")
        name = item.get("name") or item.get("title")
        if not isinstance(name, str) or not name or item.get("title", name) != name:
            raise ValueError("Missing or inconsistent Drive filename")
        if item.get("trashed"):
            continue
        grouped[name].append(item)
        if isinstance(item.get("id"), str):
            ids[item["id"]] += 1
    return grouped, ids


def _status(args, expected=()):
    root = Path(args.workspace)
    plan = _check_plan(root, expected)
    generated = (root / PLAN).stat().st_mtime_ns
    index = Path(args.drive_index)
    grouped, ids = inventory(index, generated)
    for name in (set(RECORDS) & grouped.keys()) - plan.keys():
        raise ValueError(f"Drive contains a record outside this plan: {name}")
    readback = Path(args.readback_dir) if getattr(args, "readback_dir", None) else None
    statuses = []
    for name, entry in plan.items():
        matches = grouped[name]
        state = _state(entry, matches, ids, root, readback, generated)
        statuses.append({"name": name, "state": state, "operation": entry["operation"],
                         "file_id": matches[0].get("id") if len(matches) == 1 else None})
    remaining = [row for row in statuses if row["state"] != "verified"]
    return {"command": "sync-status", "drive_complete": bool(statuses) and not remaining,
            "files": statuses, "remaining": remaining}


def sync_status(args):
    """Print the outstanding subset without updating any plan or remote file."""
    result = _status(args)
    print(json.dumps(result))
    return result


def verify_drive(args, expected_files):
    """Strict scope validation for drive.py validate, returning the file count."""
    result = _status(args, expected_files)
    if not result["drive_complete"]:
        raise ValueError("Drive verification incomplete: " + ", ".join(
            f"{row['name']} ({row['state']})" for row in result["remaining"]))
    return len(result["files"])

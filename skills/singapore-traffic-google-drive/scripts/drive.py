#!/usr/bin/env python3
"""Check connector-provided Drive inputs, plan transfers and verify readbacks.

All network operations and the shared writer lock belong to the authenticated
connector. Only stage and plan write files, both in the private local run.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import datetime as dt
import json
from pathlib import Path
import re
import subprocess
import sys

import storage


CORE = Path(__file__).resolve().parents[2] / "singapore-traffic-video-review/scripts/traffic.py"
CATALOG = "source_catalog.json"
OUTPUTS = "traffic_outputs.json"
SOURCE = re.compile(r"[0-9]{8}_[0-9]{6}_[NE][FR]\.mp4", re.ASCII | re.I)
ASSET = re.compile(r"[0-9]{8}_(?:[0-9]+_)?i[0-9]+_[A-Z]{1,3}[0-9]{1,4}[A-Z]_"
                   r"(?:[a-z0-9_]+\.(?:jpg|md)|(?:front|rear)[0-9]*\.mp4)")


def require_workspace(root):
    if not root.is_dir():
        raise ValueError("Select an existing private workspace")
    lock = root / ".traffic-writer"
    if lock.exists() or lock.is_symlink():
        raise ValueError("Writer active or interrupted. Reconcile .traffic-writer before continuing")
    cfg = storage.config(root)
    if cfg["backend"] != "drive":
        raise ValueError("A configured Drive workspace with storage.json is required")
    return cfg


@contextmanager
def local_writer(root):
    # Share the report generator's local exclusion marker. The connector must
    # also own its remote writer lock before committing any shared changes.
    lock = root / ".traffic-writer"
    lock.mkdir()
    try:
        yield
    finally:
        lock.rmdir()


def catalog(args, cfg, *, staging=False):
    """Check folder boundaries and keep metadata-only sets in chronological order."""
    root = args.workspace
    grouped, ids = storage.inventory(args.drive_index)
    sources = []
    for name, matches in grouped.items():
        is_source = SOURCE.fullmatch(name)
        is_record = name in storage.RECORDS
        if not is_source and not is_record and not ASSET.fullmatch(name):
            continue
        if len(matches) != 1:
            raise ValueError("Duplicate Drive filename: " + name)
        item = matches[0]
        uid = item.get("id")
        if not isinstance(uid, str) or not uid.strip() or ids[uid] != 1:
            raise ValueError("Missing or duplicate file ID: " + name)
        if not re.fullmatch(r"[1-9][0-9]*", str(item.get("size"))):
            raise ValueError("Missing or invalid byte size: " + name)
        if is_source:
            storage.check_source(root, item)
            dt.datetime.strptime(name[:15], "%Y%m%d_%H%M%S")
            sources.append(name)
        else:
            parent = cfg["folder_id" if is_record else "asset_folder_id"]
            if not storage.matches_parent(item, parent):
                raise ValueError("wrong_parent: " + name)
        path = root / name
        if is_record or (is_source and (path.exists() or path.is_symlink())):
            if not path.is_file() or path.is_symlink():
                raise ValueError("Missing or linked staged input: " + name)
            # A reviewed record can legitimately change before publication.
            if is_source or staging:
                if str(path.stat().st_size) != str(item["size"]):
                    raise ValueError("Staged size mismatch: " + name)
                if not storage.matches_sha256(item, path):
                    raise ValueError("Staged SHA-256 mismatch: " + name)
    if not sources:
        raise ValueError("Drive inventory has no original source files")
    if len(set(name.lower() for name in sources)) != len(sources):
        raise ValueError("Duplicate source names that differ only by case")
    local = {p.name for p in root.iterdir() if SOURCE.fullmatch(p.name)}
    if not local.issubset(sources):
        raise ValueError("Local original missing from the configured source inventory")
    storage._records(root)  # Also reject conflicting parking audit aliases.
    snapshot = {"schema_version": 1, "sources": sorted(sources)}
    if not staging:
        existing = storage._load(root / CATALOG)
        if type(existing.get("schema_version")) is not int or existing != snapshot:
            raise ValueError("Source catalog changed. Restage and reconcile the affected sets")
    return snapshot


def stage(args, cfg):
    with local_writer(args.workspace):
        snapshot = catalog(args, cfg, staging=True)
        storage.write_json(args.workspace / CATALOG, snapshot)
    return {"command": "stage", "catalog": CATALOG, "source_count": len(snapshot["sources"])}


def validate_core(root, stem, plate):
    """Use the public validation CLI so the core never needs this companion."""
    if not CORE.is_file():
        raise ValueError("Install singapore-traffic-video-review beside this companion")
    cmd = [sys.executable, str(CORE), "validate", "--workspace", str(root)]
    if stem is not None:
        if not isinstance(stem, str) or not re.fullmatch(r"[0-9]{8}_[0-9]{6}", stem):
            raise ValueError("Specify the original YYYYMMDD_HHMMSS set stem")
        cmd.extend(["--set", stem])
    if plate is not None:
        if not isinstance(plate, str) or not re.fullmatch(r"[A-Za-z]{1,3}[0-9]{1,4}[A-Za-z]", plate):
            raise ValueError("Invalid plate filter")
        cmd.extend(["--plate", plate])
    result = subprocess.run(cmd, text=True, capture_output=True)
    if result.returncode:
        raise ValueError("Local validation failed: " + result.stderr.strip())
    data = json.loads(result.stdout)
    names = data.get("assets") if isinstance(data, dict) else None
    if (not isinstance(names, list) or not names or data.get("local") != "passed"
            or any(not isinstance(n, str) or not ASSET.fullmatch(n) for n in names)
            or len(set(names)) != len(names)):
        raise ValueError("Local validation returned no valid evidence list")
    return data


def checked_files(manifest, group):
    """Reject malformed handoffs before starting any expensive frame comparisons."""
    entries = manifest.get(group)
    if not isinstance(entries, list):
        raise ValueError("Missing output group: " + group)
    by_name = {}
    for item in entries:
        if (not isinstance(item, dict) or set(item) != {"name", "operation", "bytes", "sha256"}
                or type(item["bytes"]) is not int or item["bytes"] <= 0):
            raise ValueError("Invalid output entry")
        name = item["name"]
        if (not isinstance(name, str) or name in by_name or
                (group == "assets" and not ASSET.fullmatch(name))):
            raise ValueError("Invalid or duplicate output filename")
        if group == "assets":
            allowed = ("create", "reuse", "upsert")
        else:
            allowed = ("upsert", "verify") if name == storage.REPORT else ("upsert",)
        if item["operation"] not in allowed:
            raise ValueError("Invalid operation for " + name)
        by_name[name] = item
    return by_name


def plan(args, cfg):
    root = args.workspace
    catalog(args, cfg)
    manifest = storage._load(root / OUTPUTS)
    if (type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1
            or set(manifest) != {"schema_version", "set", "plate", "records", "assets"}):
        raise ValueError("Unsupported report output schema or missing scope")
    stem, plate = manifest["set"], manifest["plate"]
    records = checked_files(manifest, "records")
    assets = checked_files(manifest, "assets")
    if not records or set(records) != set(storage._records(root)):
        raise ValueError("Incomplete or extra canonical records in local outputs")
    report_changed = storage.REPORT in records and records[storage.REPORT]["operation"] == "upsert"
    if not assets and (stem is not None or plate is not None or report_changed):
        raise ValueError("A records-only run cannot replace or scope a report")
    if assets and set(assets) != set(validate_core(root, stem, plate)["assets"]):
        raise ValueError("Asset list differs from the validated local report")
    # Recheck the handoff after the potentially long native-frame validation.
    with local_writer(root):
        if manifest != storage._load(root / OUTPUTS) or cfg != storage.config(root):
            raise ValueError("Workspace changed during validation. Reconcile and retry")
        catalog(args, cfg)
        touched = [(name, item["operation"]) for name, item in assets.items()]
        transfer = storage.save_sync_plan(root, touched, report_changed, reviewed={**records, **assets})
    return {"command": "plan", "plan": storage.PLAN, "drive": "pending",
            "records": len(transfer["records"]), "assets": len(transfer["assets"])}


def validate(args, cfg):
    catalog(args, cfg)
    checked = validate_core(args.workspace, args.set, args.plate)
    require_workspace(args.workspace)
    count = storage.verify_drive(args, checked["assets"])
    return {"command": "validate", "incidents": checked["incidents"], "local": "passed",
            "drive": "passed", "names_verified": count}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("stage", "plan", "sync-status", "validate"):
        p = commands.add_parser(name)
        p.add_argument("--workspace", type=Path, required=True)
        p.add_argument("--drive-index", type=Path, required=True)
        if name in ("sync-status", "validate"):
            p.add_argument("--readback-dir", type=Path, required=name == "validate")
        if name == "sync-status":
            p.add_argument("--require-asset-hashes", action="store_true", help="Hashes are always checked")
        if name == "validate":
            p.add_argument("--set")
            p.add_argument("--plate")
    args = parser.parse_args()
    args.workspace = args.workspace.resolve()
    try:
        cfg = require_workspace(args.workspace)
        if args.command == "sync-status":
            storage.sync_status(args)
            return
        action = {"stage": stage, "plan": plan, "validate": validate}[args.command]
        print(json.dumps(action(args, cfg)))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()

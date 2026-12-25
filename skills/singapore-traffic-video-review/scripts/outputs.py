"""File contract for a local report run. No external services required."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

SCHEMA = 1
CATALOG = "source_catalog.json"
MANIFEST = "traffic_outputs.json"
REPORT = "driving_violations_report.txt"
AUDITS = ("parking_review_audit.tsv", "parking_audit.tsv")
RECORDS = (REPORT, "candidates.tsv", "review_manifest.tsv", *AUDITS, "review_events.tsv")
ASSET = re.compile(r"\d{8}_(?:\d+_)?i\d+_[A-Z0-9]+_\w+\.(?:mp4|jpg|md)", re.ASCII)


def source_names(root, pattern):
    """Use local originals by default. A catalog can account for unstaged sets."""
    available = set()
    for path in root.iterdir():
        if pattern.fullmatch(path.name):
            if not path.is_file() or path.is_symlink():
                raise ValueError("Original must be a regular file: " + path.name)
            available.add(path.name)
    path = root / CATALOG
    if not path.exists() and not path.is_symlink():
        return sorted(available)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Invalid source catalog path")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if (not isinstance(data, dict) or set(data) != {"schema_version", "sources"}
            or type(data["schema_version"]) is not int or data["schema_version"] != SCHEMA
            or not isinstance(data["sources"], list)
            or not all(isinstance(n, str) and pattern.fullmatch(n) for n in data["sources"])):
        raise ValueError("Invalid source catalog. Expected version 1 and original filenames")
    names = data["sources"]
    if len({n.lower() for n in names}) != len(names):
        raise ValueError("Duplicate source in catalog")
    if available - set(names):
        raise ValueError("Source catalog omits a local original. Refresh it before continuing.")
    return names


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


def write_json(path, data):
    """Replace one JSON file atomically in its own directory."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, prefix=".writing-") as stream:
        tmp = Path(stream.name)
    try:
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def snapshot(root, touched=(), report_changed=False, *, target=None, plate=None):
    """Describe just this operation's assets and the current canonical records."""
    def entry(name, operation):
        path = root / name
        if not path.is_file() or path.is_symlink() or not path.stat().st_size:
            raise ValueError("Missing, empty or linked output: " + name)
        return dict(name=name, operation=operation, bytes=path.stat().st_size,
                    sha256=sha256_file(path).hex())

    names = [name for name in RECORDS if (root / name).exists()]
    if all(name in names for name in AUDITS):
        raise ValueError("Ambiguous parking audit names. Reconcile before continuing.")
    if not names:
        raise ValueError("No canonical records")
    if any(not ASSET.fullmatch(n) or len(n) >= 50 for n, _ in touched):
        raise ValueError("Unexpected evidence filename")
    if len(set(n for n, _ in touched)) != len(touched):
        raise ValueError("Duplicate evidence filename")
    records = [entry(n, "verify" if n == REPORT and not report_changed else "upsert")
               for n in names]
    assets = [entry(n, op) for n, op in touched]
    data = dict(schema_version=SCHEMA, records=records, assets=assets, set=target, plate=plate)
    write_json(root / MANIFEST, data)
    return data

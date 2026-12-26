"""Exercise an isolated copy of the core with no sibling installed."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fixtures import make_clip, SKILL, populate


class Standalone(unittest.TestCase):
    stem = "20261201_120000"
    video = stem + "_NF.mp4"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = Path(tmp.name) / "work"
        self.run_dir.mkdir()
        install = Path(tmp.name) / "skills" / SKILL.name
        shutil.copytree(SKILL, install, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        self.cli = install / "scripts" / "traffic.py"
        make_clip(self.run_dir / self.video)

    def call(self, *args, ok=True):
        proc = subprocess.run([sys.executable, "-E", str(self.cli), *args,
                               "--workspace", str(self.run_dir)],
                              cwd=self.run_dir, capture_output=True, text=True)
        if not ok:
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            return
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertFalse({"drive", "drive_complete", "drive_commit_pending", "plan"} & result.keys())
        return result

    def test_package_contains_no_drive_integration(self):
        folder = self.cli.parents[1]
        disallowed = ("google drive", "drive-index", "drive_index", "traffic_sync_plan",
                      "storage.json", "parent_folder_id", "sync-status", "readback-dir",
                      "writer_doc_id", "singapore-traffic-google-drive", "references/publish.md")
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix in {".md", ".py", ".yaml", ".json", ".tsv"}:
                contents = path.read_text(encoding="utf-8").lower()
                for marker in disallowed:
                    self.assertNotIn(marker, contents, str(path.relative_to(folder)))

    def test_only_local_files_and_neutral_outputs(self):
        # Foreign configuration in an old run must never affect local processing.
        self.assertFalse((self.cli.parent / "storage.py").exists())
        sentinels = ["storage.json", "traffic_sync_plan.json"]
        for name in sentinels:
            (self.run_dir / name).write_text("do not parse or replace me")
        case = ["--case", "isolated"]
        prepared = self.call("prepare", *case, "--video", self.video, "--at", "1",
                             "--slug", "park_dbl_yel")
        path = Path(prepared["draft"])
        path.write_text(json.dumps(populate(json.loads(path.read_text()))))
        self.assertEqual(self.call("next", *case)["status"], "ready")
        result = self.call("complete", *case)
        checked = self.call("validate", "--set", self.stem)
        self.assertEqual(checked["local"], "passed")
        self.assertEqual(result["outputs"], "traffic_outputs.json")
        handoff = json.loads((self.run_dir / result["outputs"]).read_text())
        self.assertEqual(handoff["schema_version"], 1)
        self.assertEqual(set(handoff), {"schema_version", "assets", "records", "set", "plate"})
        self.assertEqual(handoff["set"], self.stem)
        self.assertIsNone(handoff["plate"])
        self.assertCountEqual(checked["assets"], [a["name"] for a in handoff["assets"]])
        self.assertEqual(len(checked["assets"]), 2)
        self.assertEqual(len(handoff["records"]), 5)
        for entry in handoff["records"] + handoff["assets"]:
            self.assertEqual(set(entry), {"name", "operation", "bytes", "sha256"})
            self.assertEqual(Path(entry["name"]).name, entry["name"])
            self.assertNotIn(entry["name"], [self.video, *sentinels])
            data = (self.run_dir / entry["name"]).read_bytes()
            self.assertEqual(entry["bytes"], len(data))
            self.assertEqual(entry["sha256"], hashlib.sha256(data).hexdigest())
        for name in sentinels:
            self.assertEqual((self.run_dir / name).read_text(), "do not parse or replace me")
        self.call("review", "--drive-index", "inventory.json", ok=False)
        self.call("sync-status", ok=False)

    def test_invalid_catalog_rejected_before_writing_records(self):
        catalog = self.run_dir / "source_catalog.json"
        for sources in ([self.video, self.video], ["../" + self.video],
                        [self.stem + "_NR.mp4"], [self.video, "notes.md"]):
            with self.subTest(sources=sources):
                catalog.write_text(json.dumps({"schema_version": 1, "sources": sources}))
                self.call("review", ok=False)
                self.assertFalse((self.run_dir / "review_manifest.tsv").exists())
        catalog.write_text(json.dumps({"schema_version": 99, "sources": [self.video]}))
        self.call("review", ok=False)
        self.assertFalse((self.run_dir / "traffic_outputs.json").exists())

    def test_validate_checks_only_represented_sets_and_reports_unchecked_rows(self):
        # A catalog reserves set 1 for a clip absent from this partial workspace.
        catalog = {"schema_version": 1, "sources": ["20261201_110000_NF.mp4", self.video]}
        (self.run_dir / "source_catalog.json").write_text(json.dumps(catalog))
        case = ["--case", "scope"]
        draft = Path(self.call("prepare", *case, "--video", self.video, "--at", "1",
                               "--slug", "park_dbl_yel")["draft"])
        draft.write_text(json.dumps(populate(json.loads(draft.read_text()))))
        self.call("complete", *case)
        report = self.run_dir / "driving_violations_report.txt"
        header, row = report.read_text().splitlines()
        unstaged = row.replace("2_i1", "1_i1")
        historical = row.replace("2026-12-01", "2026-11-30").replace("20261201", "20261130")
        report.write_text("\n".join([header, row, unstaged, historical]) + "\n")
        self.assertEqual(self.call("validate")["unchecked_rows"], 2)
        # The same orphan row is an error once its set is fully staged.
        make_clip(self.run_dir / catalog["sources"][0])
        self.call("validate", ok=False)
        self.assertEqual(self.call("validate", "--set", self.stem)["unchecked_rows"], 2)
        with report.open("a") as stream:
            stream.write(row.replace("2_i1", "2_i99").replace("TST1001K", "TST1002H") + "\n")
        self.call("validate", ok=False)
        self.call("validate", "--set", self.stem, ok=False)
        result = self.call("validate", "--set", self.stem, "--plate", "TST1001K")
        self.assertEqual(result["unchecked_rows"], 3)

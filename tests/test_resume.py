"""Persist open decisions across private workspaces without copier-specific state."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from fixtures import make_clip, SKILL, populate

CLI = SKILL / "scripts/traffic.py"


class ResumeTest(unittest.TestCase):
    video = "20261201_120000_NF.mp4"
    rear = "20261201_120000_NR.mp4"
    support = "20261201_115900_NF.mp4"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "first"
        self.root.mkdir()
        self.src = self.root / self.video
        make_clip(self.src)
        for clip in [self.rear, self.support]:
            shutil.copyfile(self.src, self.root / clip)
        prepared = self.cli("prepare", "--video", self.video, "--at", "1", "--slug",
                            "park_dbl_yel", "--support", self.support)
        self.draft = Path(prepared["draft"])
        self.before = populate(json.loads(self.draft.read_text()))
        self.before.update(decision="needs_user_review", plate="", confirmation_source="",
                           plate_confidence="medium", reason="Confirm the third digit?",
                           reads=[[self.support, t, "T S T 1 0 ? 1 K"] for t in (1, 1.25, 1.5)])
        self.draft.write_text(json.dumps(self.before))
        self.assertFalse(self.cli("complete")["verify_images"])

    def cli(self, cmd, *opts, ok=True):
        case = ["--case", "open01"] if cmd != "confirm" else []
        p = subprocess.run([sys.executable, str(CLI), cmd, "--workspace", str(self.root),
                            *case, *opts], text=True, capture_output=True)
        if not ok:
            self.assertNotEqual(p.returncode, 0, p.stdout)
            return json.loads(p.stderr)["error"]
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def rows(self, name):
        with (self.root / name).open(newline="") as f:
            return list(csv.DictReader(f, delimiter="\t"))

    def restage(self):
        old = self.root
        self.root = self.base / "second"
        self.root.mkdir()
        for path in old.iterdir():
            if path.suffix in {".mp4", ".tsv"}:
                shutil.copyfile(path, self.root / path.name)

    def confirm(self, ok=True):
        return self.cli("confirm", "--video", self.video, "--plate", "TST1001K",
                        "--candidate-time", "1.0", "--user-confirmed",
                        "--vehicle-link-evidence", "Explicit reply after checking same vehicle", ok=ok)

    def test_resume_reply_and_retry_without_duplicate(self):
        self.restage()
        self.assertIn("resume", self.cli("next", ok=False))
        recovered = self.cli("resume")
        self.assertEqual(recovered["source_check"], "matched")
        path = Path(recovered["draft"])
        d = json.loads(path.read_text())
        self.assertEqual(d, self.before)
        self.assertIn("already exists", self.cli("resume", ok=False))
        d.update(plate="TST1001K", decision="confirmed", confirmation_source="user_explicit",
                 user_confirmation="User supplied the missing digit", plate_confidence="high",
                 reason="Confirmed after reopening the linked footage.")
        path.write_text(json.dumps(d))
        self.assertEqual(self.cli("next")["status"], "ready")
        for _ in range(2):
            self.assertEqual(self.cli("complete")["decision"], "confirmed")
            self.assertEqual(len(self.rows("candidates.tsv")), 1)
            self.assertEqual(len(self.rows("driving_violations_report.txt")), 1)
            self.assertEqual(len(self.rows("review_events.tsv")), 2)
            self.assertEqual(len(list(self.root.glob("*_i1_*.mp4"))), 3)
        self.assertIn("third digit", self.rows("review_events.tsv")[-1]["note"])

    def test_different_original_rejected_and_records_preserved(self):
        self.restage()
        path = self.root / self.support
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        self.assertIn("Source changed", self.cli("resume", ok=False))
        self.assertFalse((self.root / ".reviews/open01").exists())
        self.assertEqual(len(self.rows("review_events.tsv")), 1)
        self.assertEqual(self.rows("candidates.tsv")[0]["status"], "needs_user_review")

    def test_shortcut_updates_saved_draft(self):
        self.assertEqual(self.confirm()["status"], "confirmed")
        self.assertEqual(json.loads(self.draft.read_text())["decision"], "confirmed")
        self.assertEqual(self.cli("complete")["decision"], "confirmed")
        self.assertEqual(len(self.rows("review_events.tsv")), 2)
        self.assertEqual(len(self.rows("driving_violations_report.txt")), 1)

    def test_shortcut_does_not_overwrite_unsaved_observations(self):
        edited = {**self.before, "reason": "Updated observations from paired view"}
        self.draft.write_text(json.dumps(edited))
        self.assertIn("draft has changed", self.confirm(ok=False))
        self.assertEqual(json.loads(self.draft.read_text()), edited)
        self.assertEqual(self.rows("candidates.tsv")[0]["status"], "needs_user_review")

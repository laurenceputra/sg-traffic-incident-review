"""Offline round trips through two independently invoked skill CLIs."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from drive_fixtures import CONFIG, SCRIPT
from fixtures import make_clip, SKILL, populate

CORE = SKILL / "scripts/traffic.py"


class DriveCompanion(unittest.TestCase):
    stem = "20261201_120000"
    front = stem + "_NF.mp4"
    rear = stem + "_NR.mp4"
    earlier = "20261201_115900_NF.mp4"

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.source = Path(temp.name) / cls.front
        make_clip(cls.source)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "storage.json"
        self.config.write_text(json.dumps(CONFIG))
        self.index = self.root / "inventory.json"
        self.catalog = self.root / "source_catalog.json"
        self.handoff = self.root / "traffic_outputs.json"
        self.plan = self.root / "traffic_sync_plan.json"
        self.downloads = self.root / "fresh"
        self.downloads.mkdir()
        self.files = [dict(name=name, id="src-" + str(i), size=self.source.stat().st_size,
                           parent_ids=["sources"]) for i, name in enumerate([self.front, self.rear, self.earlier])]
        for name in [self.front, self.rear]:
            shutil.copyfile(self.source, self.root / name)
        self.inventory()

    def inventory(self, **extra):
        self.index.write_text(json.dumps(dict(files=self.files, **extra)))

    def invoke(self, cli, *args, ok=True):
        proc = subprocess.run([sys.executable, "-E", str(cli), *args, "--workspace", str(self.root)],
                              capture_output=True, text=True)
        if not ok:
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            self.assertNotIn("Traceback", proc.stderr)
            return proc.stderr
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def drive(self, command, *args, ok=True):
        return self.invoke(SCRIPT, command, *args, "--drive-index", str(self.index), ok=ok)

    def complete(self, pending=False):
        self.drive("stage")
        catalog = json.loads(self.catalog.read_text())
        self.assertEqual(set(catalog), {"schema_version", "sources"})
        self.assertEqual(catalog["schema_version"], 1)
        self.assertCountEqual(catalog["sources"], [self.front, self.rear, self.earlier])
        self.assertFalse((self.root / self.earlier).exists())
        case = ["--case", "test"]
        prepared = self.invoke(CORE, "prepare", *case, "--video", self.front,
                               "--slug", "park_dbl_yel", "--at", "1")
        draft = Path(prepared["draft"])
        data = populate(json.loads(draft.read_text()))
        data.update(plate_photo=[self.rear, 3], photo_comparison="Synthetic rear plate is clearer")
        if pending:
            data.update(decision="needs_user_review", plate="", reads=[], plate_confidence="low",
                        reason="Please confirm the missing digit", confirmation_source="")
        draft.write_text(json.dumps(data))
        result = self.invoke(CORE, "complete", *case)
        self.assertEqual(result["local"], "passed")
        self.assertEqual(result["decision"], data["decision"])
        self.assertFalse(self.plan.exists())
        return json.loads(self.handoff.read_text())

    def simulate_delivery(self):
        # Test doubles only. Real readback must come from the authenticated connector.
        plan = json.loads(self.plan.read_text())
        for group, parent in (("records", "reports"), ("assets", "assets")):
            for entry in plan[group]:
                name = entry["name"]
                self.assertEqual(entry["parent_folder_id"], parent)
                self.files.append(dict(name=name, id="verified-" + name, size=str(entry["bytes"]),
                                       parent_ids=[parent]))
                shutil.copyfile(self.root / name, self.downloads / name)
        self.inventory()

    def test_stage_rejects_incomplete_or_misdirected_inputs(self):
        lock = self.root / ".traffic-writer"
        lock.mkdir()
        self.drive("stage", ok=False)
        self.assertTrue(lock.is_dir())
        lock.rmdir()
        self.config.unlink()
        self.drive("stage", ok=False)
        self.config.write_text(json.dumps(CONFIG))
        self.inventory(next_page_token="more")
        self.drive("stage", ok=False)
        self.assertFalse(self.catalog.exists())
        original = self.files[0].copy()
        for bad in [dict(parent_ids=["reports"]), dict(id=self.files[1]["id"]),
                    dict(size=1), dict(id=""), dict(name=self.rear)]:
            with self.subTest(bad=bad):
                self.files[0] = {**original, **bad}
                self.inventory()
                self.drive("stage", ok=False)
                self.assertFalse(self.catalog.exists())
        self.files[0] = original
        self.files.append({**original, "id": "duplicate", "name": self.front.lower()})
        self.inventory()
        self.drive("stage", ok=False)
        self.files.pop()
        self.files.append(dict(name="candidates.tsv", id="candidate", size=8, parent_ids=["reports"]))
        self.inventory()
        self.drive("stage", ok=False)  # Record listed but missing locally.
        (self.root / "candidates.tsv").write_text("wrong")
        self.drive("stage", ok=False)  # Staged copy has wrong size.
        self.assertFalse(self.catalog.exists())

    def test_stage_checks_supplied_hashes_before_review_changes_records(self):
        self.files[0]["sha256_checksum"] = "0" * 64
        self.inventory()
        self.assertIn("SHA-256", self.drive("stage", ok=False))
        self.files[0]["sha256_checksum"] = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.invoke(CORE, "review")
        candidate = self.root / "candidates.tsv"
        self.files.append(dict(name=candidate.name, id="candidate", size=candidate.stat().st_size,
                               parent_ids=["reports"], sha256Checksum="0" * 64))
        self.inventory()
        self.assertIn("SHA-256", self.drive("stage", ok=False))
        self.files[-1]["sha256Checksum"] = hashlib.sha256(candidate.read_bytes()).hexdigest()
        self.inventory()
        self.complete(pending=True)
        self.assertNotEqual(self.files[-1]["sha256Checksum"], hashlib.sha256(candidate.read_bytes()).hexdigest())
        self.drive("plan")

    def test_stage_plan_readback_and_scope(self):
        handoff = self.complete()
        self.assertEqual(len(handoff["assets"]), 4)
        self.assertTrue(all(a["name"].startswith("20261201_2_i1_") for a in handoff["assets"]))
        before = self.handoff.read_bytes()
        self.drive("plan")
        plan = json.loads(self.plan.read_text())
        self.assertTrue(plan["commit_required"])
        self.assertEqual(len(plan["records"]), 5)
        self.assertEqual(len(plan["assets"]), 4)
        self.assertEqual({x["name"] for x in plan["assets"]}, {x["name"] for x in handoff["assets"]})
        self.simulate_delivery()
        self.assertFalse(self.drive("sync-status")["drive_complete"])
        opts = ["--set", self.stem]
        self.drive("validate", *opts, ok=False)
        opts.extend(["--readback-dir", str(self.downloads)])
        lock = self.root / ".traffic-writer"
        lock.mkdir()
        self.drive("sync-status", *opts[2:], ok=False)
        self.drive("validate", *opts, ok=False)
        lock.rmdir()
        self.assertEqual(self.drive("validate", *opts)["drive"], "passed")
        self.assertTrue(self.drive("sync-status", *opts[2:])["drive_complete"])
        self.assertEqual(self.handoff.read_bytes(), before)
        self.files[-1]["parent_ids"] = ["elsewhere"]
        self.inventory()
        self.assertFalse(self.drive("sync-status", *opts[2:])["drive_complete"])
        self.drive("validate", *opts, ok=False)
        self.files[-1]["parent_ids"] = ["assets"]
        self.inventory()
        plate = next(self.downloads.glob("*_plate.jpg"))
        plate.unlink()
        self.drive("validate", *opts, ok=False)
        shutil.copyfile(self.root / plate.name, plate)
        (self.downloads / "driving_violations_report.txt").write_text("wrong bytes")
        self.drive("validate", *opts, ok=False)

    def test_no_plan_for_stale_missing_or_tampered_handoff(self):
        self.drive("stage")
        self.drive("plan", ok=False)
        self.assertFalse(self.plan.exists())
        handoff = self.complete()
        catalog = self.catalog.read_bytes()
        self.catalog.write_text(json.dumps(dict(schema_version=1, sources=[self.front, self.rear])))
        self.drive("plan", ok=False)
        self.catalog.write_bytes(catalog)
        hidden = self.root / "unrelated.jpg"
        hidden.write_bytes(b"private scratch file")
        for change in ("missing_record", "missing_asset", "unrelated_asset", "wrong_hash", "wrong_set",
                       "invalid_schema", "extra_key", "bad_record_action", "bad_asset_action"):
            with self.subTest(change=change):
                bad = copy.deepcopy(handoff)
                if change == "missing_record":
                    bad["records"].pop()
                elif change == "missing_asset":
                    bad["assets"].pop()
                elif change == "unrelated_asset":
                    bad["assets"].append(dict(name=hidden.name, operation="create", bytes=hidden.stat().st_size,
                                              sha256=hashlib.sha256(hidden.read_bytes()).hexdigest()))
                elif change == "wrong_hash":
                    bad["records"][0]["sha256"] = "0" * 64
                elif change == "wrong_set":
                    bad["set"] = "20261201_115900"
                elif change == "invalid_schema":
                    bad["schema_version"] = True
                elif change == "extra_key":
                    bad["folder_id"] = "overridden"
                elif change == "bad_record_action":
                    bad["records"][0]["operation"] = "reuse"
                elif change == "bad_asset_action":
                    bad["assets"][0]["operation"] = "verify"
                self.handoff.write_text(json.dumps(bad))
                self.drive("plan", ok=False)
                self.assertFalse(self.plan.exists())
        self.handoff.write_text(json.dumps(handoff))
        (self.root / "review_events.tsv").write_text("changed after local completion")
        self.drive("plan", ok=False)
        self.assertFalse(self.plan.exists())

    def test_open_case_has_records_only_and_no_delivery_claim(self):
        self.complete(pending=True)
        self.drive("plan")
        plan = json.loads(self.plan.read_text())
        self.assertEqual(plan["assets"], [])
        self.assertEqual(len(plan["records"]), 4)
        self.assertFalse((self.root / "driving_violations_report.txt").exists())
        self.simulate_delivery()
        opts = ["--readback-dir", str(self.downloads)]
        self.assertTrue(self.drive("sync-status", *opts)["drive_complete"])
        self.drive("validate", "--set", self.stem, *opts, ok=False)

    def test_pending_plan_survives_record_only_update_and_config_change(self):
        self.complete()
        self.drive("plan")
        saved = self.plan.read_bytes()
        self.invoke(CORE, "review")
        self.assertFalse(json.loads(self.handoff.read_text())["assets"])
        self.assertEqual(self.plan.read_bytes(), saved)
        self.drive("plan")
        self.assertEqual(json.loads(self.plan.read_text())["assets"], json.loads(saved)["assets"])
        before = self.plan.read_bytes()
        self.config.write_text(json.dumps({**CONFIG, "asset_folder_id": "different"}))
        self.drive("plan", ok=False)
        self.assertEqual(self.plan.read_bytes(), before)

    def test_reverse_order_reconciles_pending_evidence(self):
        self.drive("stage")

        def confirm(case, video, plate, first, *, speed=False):
            slug = "road_hog" if speed else "park_dbl_yel"
            prepared = self.invoke(CORE, "prepare", "--case", case, "--video", video,
                                   "--slug", slug, "--at", str(first))
            draft = Path(prepared["draft"])
            data = populate(json.loads(draft.read_text()), plate)
            data["first_s"] = first
            draft.write_text(json.dumps(data))
            if speed:
                segments = [dict(kind="markings", clip=video, subject="target", pitch_m=12,
                                 crossings_s=[2, 2.5, 3], landmarks="Synthetic edges",
                                 source="Synthetic geometry", uncertainty="Synthetic bounds")]
                (self.root / (case + "_speed.json")).write_text(json.dumps(
                    dict(plate=plate, context="Synthetic", limit="Synthetic", segments=segments)))
            self.invoke(CORE, "complete", "--case", case)
            return {a["name"] for a in json.loads(self.handoff.read_text())["assets"]}

        def planned():
            return {a["name"] for a in json.loads(self.plan.read_text())["assets"]}

        # An independent pending set survives even when its original is not staged.
        shutil.copyfile(self.source, self.root / self.earlier)
        other = confirm("other_set", self.earlier, "TST1003E", 1, speed=True)
        self.drive("plan")
        (self.root / self.earlier).unlink()
        old = confirm("later", self.front, "TST1001K", 2, speed=True)
        self.assertEqual(len(old), 4)
        self.drive("plan")
        self.assertEqual(planned(), old | other)
        previous = self.plan.read_bytes()
        current = confirm("earlier", self.front, "TST1002H", 1)
        self.assertEqual(len(current), 7)
        self.assertEqual(len(current | old), 11)
        self.invoke(CORE, "review")
        self.assertIn("Report changed since pending plan", self.drive("plan", ok=False))
        self.assertEqual(self.plan.read_bytes(), previous)
        self.invoke(CORE, "finalize", "--set", self.stem)
        self.drive("plan")
        self.assertEqual(planned(), current | other)

        # Legacy pending entries can already have been uploaded. They are not
        # transfer obligations once superseded, and need not still exist locally.
        legacy = json.loads(self.plan.read_bytes())
        legacy["assets"].extend(a for a in json.loads(previous)["assets"] if a["name"] in old)
        mistargeted = copy.deepcopy(legacy)
        mistargeted["assets"][-1]["parent_folder_id"] = "elsewhere"
        self.plan.write_text(json.dumps(mistargeted))
        saved = self.plan.read_bytes()
        self.assertIn("Invalid or duplicate earlier pending asset", self.drive("plan", ok=False))
        self.assertEqual(self.plan.read_bytes(), saved)
        self.plan.write_text(json.dumps(legacy))
        obsolete = sorted(old)[0]
        size = (self.root / obsolete).stat().st_size
        (self.root / obsolete).unlink()
        self.files.append(dict(name=obsolete, id="old-evidence", size=size, parent_ids=["assets"]))
        self.inventory()
        self.drive("plan")
        self.assertEqual(planned(), current | other)
        self.assertTrue(all((self.root / name).is_file() for name in old - {obsolete}))

        # A partial rerun and a subsequent records-only handoff must keep the
        # other plate and its Markdown, and the report write must stay pending.
        self.invoke(CORE, "finalize", "--set", self.stem, "--plate", "TST1002H")
        self.assertEqual(len(json.loads(self.handoff.read_text())["assets"]), 3)
        self.drive("plan")
        self.assertEqual(planned(), current | other)
        self.invoke(CORE, "review")
        self.drive("plan")
        self.assertEqual(planned(), current | other)
        report = next(r for r in json.loads(self.plan.read_text())["records"]
                      if r["name"] == "driving_violations_report.txt")
        self.assertEqual(report["operation"], "upsert")

        self.simulate_delivery()
        opts = ["--readback-dir", str(self.downloads)]
        result = self.drive("sync-status", *opts)
        self.assertTrue(result["drive_complete"])
        self.assertNotIn(obsolete, {f["name"] for f in result["files"]})
        self.assertEqual(self.drive("validate", "--set", self.stem, *opts)["drive"], "passed")
        shutil.copyfile(self.source, self.root / self.earlier)
        self.assertEqual(self.drive("validate", "--set", self.earlier[:15], *opts)["drive"], "passed")

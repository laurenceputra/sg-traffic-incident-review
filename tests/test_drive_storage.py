"""Offline connector simulations with isolated source, staging and readback."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest

from drive_fixtures import storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = dict(backend="drive", source_folder_id="source", folder_id="reports",
                        asset_folder_id="evidence", writer_doc_id="writer")
        self.cfg_path = self.root / "storage.json"
        self.cfg_path.write_text(json.dumps(self.cfg))
        self.args = SimpleNamespace(workspace=self.root, drive_index=self.root / "index.json",
                                    readback_dir=self.root / "readback")
        self.args.readback_dir.mkdir()
        self.records = [n for n in storage.RECORDS if n != "parking_audit.tsv"]
        self.assets = ["synthetic_photo.jpg", "synthetic_front.mp4", "synthetic_speed.md"]
        for name in self.records + self.assets:
            (self.root / name).write_bytes(b"fixture-contents")
        self.plan = self.build()
        self.files = []
        for i, entry in enumerate(self.plan["records"] + self.plan["assets"]):
            self.files.append(dict(name=entry["name"], id=f"fake{i}",
                                   parent_ids=[entry["parent_folder_id"]], size=str(entry["bytes"])))
            shutil.copyfile(self.root / entry["name"], self.args.readback_dir / entry["name"])
        self.inventory()

    def build(self):
        return storage.save_sync_plan(self.root, [(n, "reuse") for n in self.assets], True)

    def inventory(self):
        self.args.drive_index.write_text(json.dumps({"files": self.files}))

    def status(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return storage.sync_status(self.args)

    def test_local_default_cannot_approve_drive(self):
        self.cfg_path.unlink()
        plan = self.build()
        self.assertFalse(plan["commit_required"])
        self.assertEqual(plan["backend"], "local")
        with self.assertRaisesRegex(ValueError, "configured"):
            self.status()

    def test_drive_all_five_records_including_audit_alias(self):
        self.assertEqual(len(self.plan["records"]), 5)
        self.assertEqual(storage.verify_drive(self.args, self.assets), 8)
        old = self.root / "parking_review_audit.tsv"
        new = self.root / "parking_audit.tsv"
        shutil.copyfile(old, new)
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            self.build()
        old.unlink()
        self.assertIn(new.name, [a["name"] for a in self.build()["records"]])

    def test_unique_real_id_folder_and_alias(self):
        original = self.files[-1].copy()
        for change, state in ((dict(parent_ids=["elsewhere"]), "wrong_parent"),
                              (dict(id=self.files[0]["id"]), "invalid_id"),
                              (dict(id=""), "invalid_id"), (dict(size="9"), "mismatch")):
            with self.subTest(change=change):
                self.files[-1] = {**original, **change}
                self.inventory()
                self.assertEqual(self.status()["remaining"][0]["state"], state)
                with self.assertRaisesRegex(ValueError, state):
                    storage.verify_drive(self.args, self.assets)
        self.files[-1] = original
        original["parents"] = original.pop("parent_ids")
        original["title"] = original.pop("name")
        self.inventory()
        self.assertTrue(self.status()["drive_complete"])

    def test_matching_readback_cannot_override_contradictory_drive_hash(self):
        item = self.files[-1]
        item.update(sha256Checksum=self.plan["assets"][-1]["sha256"].upper(), sha256_checksum=None)
        self.inventory()
        self.assertTrue(self.status()["drive_complete"])
        item["sha256_checksum"] = "0" * 64
        self.inventory()
        self.assertEqual(self.status()["remaining"][0]["state"], "mismatch")
        with self.assertRaisesRegex(ValueError, "mismatch"):
            storage.verify_drive(self.args, self.assets)

    def test_invalid_or_retargeted_config(self):
        self.cfg_path.write_text(json.dumps({**self.cfg, "folder_id": "evidence"}))
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.build()
        self.cfg_path.write_text(json.dumps({**self.cfg, "folder_id": "another"}))
        with self.assertRaisesRegex(ValueError, "destination"):
            self.status()

    def test_partial_resume_hashes_every_file(self):
        file = self.args.readback_dir / self.assets[0]
        file.write_bytes(b"f" * file.stat().st_size)
        self.assertEqual(self.status()["remaining"][0]["state"], "mismatch")
        file.unlink()
        self.assertEqual(self.status()["remaining"][0]["state"], "pending_verification")
        shutil.copyfile(self.root / file.name, file)
        self.assertTrue(self.status()["drive_complete"])
        self.assertEqual(self.status(), self.status())

    def test_reject_same_file_hardlink_and_reused_local_path(self):
        file = self.args.readback_dir / self.assets[0]
        file.unlink()
        file.hardlink_to(self.root / file.name)
        self.assertEqual(self.status()["remaining"][0]["state"], "stale_or_linked")
        self.args.readback_dir = self.root
        self.assertFalse(self.status()["drive_complete"])

    def test_unplanned_assets_records_and_changed_staging(self):
        with self.assertRaisesRegex(ValueError, "Incomplete plan"):
            storage.verify_drive(self.args, [*self.assets, "missing.jpg"])
        with self.assertRaisesRegex(ValueError, "Invalid publication"):
            storage.save_sync_plan(self.root, [("../untrusted.mp4", "create")], True)
        self.files.append(dict(name="parking_audit.tsv", id="other", parent_ids=["reports"]))
        self.inventory()
        with self.assertRaisesRegex(ValueError, "outside this plan"):
            self.status()
        (self.root / self.records[0]).write_text("new")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.status()

    def test_source_parent_is_enforced(self):
        storage.check_source(self.root, dict(id="s", parents=["source"]))
        with self.assertRaisesRegex(ValueError, "source parent"):
            storage.check_source(self.root, dict(id="s", parents=["reports"]))

    def test_pending_assets_survive_candidate_only_update(self):
        plan=storage.save_sync_plan(self.root,[],False)
        self.assertEqual(plan["assets"],self.plan["assets"])

    def test_candidate_only_no_report_or_media(self):
        (self.root/storage.PLAN).unlink()  # standalone run
        (self.root / storage.REPORT).unlink()
        plan = storage.save_sync_plan(self.root, [], False)
        self.assertEqual(plan["assets"], [])
        self.assertEqual(len(plan["records"]), 4)


if __name__ == "__main__":
    unittest.main()

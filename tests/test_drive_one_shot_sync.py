"""Synthetic connector readback tests. These do not verify real traffic evidence."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from drive_fixtures import CONFIG, SCRIPT, storage

class OneShotSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.report=self.root/'driving_violations_report.txt'
        self.report.write_text('header\nTST1001K\n')
        self.candidates=self.root/'candidates.tsv'
        self.candidates.write_text('header\nconfirmed\n')
        (self.root/"storage.json").write_text(json.dumps(CONFIG))
        self.plan=storage.save_sync_plan(self.root,[],True)
        self.index=self.root/'drive-index.json'
        self.readback=self.root/'readback'
        self.readback.mkdir()
    def status(self):
        p=subprocess.run([sys.executable,str(SCRIPT),'sync-status','--workspace',str(self.root),'--drive-index',str(self.index),'--readback-dir',str(self.readback)],capture_output=True,text=True,check=True)
        return json.loads(p.stdout)
    def inventory(self, omit=()):
        self.index.write_text(json.dumps({'files':[{'name':r['name'],'id':'verified-'+r['name'],'size':r['bytes'],'parent_ids':['reports']} for r in self.plan['records'] if r['name'] not in omit]}))
    def test_partial_failure_resumes_only_missing_record(self):
        self.inventory(omit={'driving_violations_report.txt'})
        (self.readback/'candidates.tsv').write_bytes(self.candidates.read_bytes())
        first=self.status()
        self.assertFalse(first['drive_complete'])
        self.assertEqual({x['name'] for x in first['remaining']},{'driving_violations_report.txt'})
        self.inventory()
        (self.readback/'driving_violations_report.txt').write_bytes(self.report.read_bytes())
        second=self.status()
        self.assertTrue(second['drive_complete'])
        self.assertEqual(second['remaining'],[])
        self.assertEqual(self.status(),second) # idempotent rerun
    def test_same_size_stale_report_not_verified(self):
        self.inventory()
        (self.readback/'candidates.tsv').write_bytes(self.candidates.read_bytes())
        (self.readback/'driving_violations_report.txt').write_bytes(b'header\nTST1001L\n')
        result=self.status()
        self.assertFalse(result['drive_complete'])
        self.assertEqual(next(x['state'] for x in result['files'] if x['name']=='driving_violations_report.txt'),'mismatch')
    def test_no_readback_never_means_complete(self):
        self.inventory()
        result=self.status()
        self.assertFalse(result['drive_complete'])
        self.assertTrue(all(x['state']=='pending_verification' for x in result['files']))
    def test_duplicate_report_is_failure(self):
        self.inventory()
        inv=json.loads(self.index.read_text())
        inv['files'].append(dict(inv['files'][0], id='duplicate-id'))
        self.index.write_text(json.dumps(inv))
        result=self.status()
        self.assertFalse(result['drive_complete'])
        self.assertIn('duplicate', [x['state'] for x in result['files']])

if __name__=='__main__':unittest.main()

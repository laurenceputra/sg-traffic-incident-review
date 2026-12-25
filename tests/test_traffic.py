"""Regression for 2000-10-19 two-incident case; synthetic videos test plumbing only.

Never confuse these generated test videos with actual evidence.
"""
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fixtures import SKILL, make_clip, structured
SCRIPT=SKILL/'scripts'/'traffic.py'
REGISTRY=SKILL/'references'/'offence_slugs.tsv'

class TestTraffic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.video = Path(tmp.name) / "pattern.mp4"
        make_clip(cls.video, seconds=19)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        for name in ('20001019_121000_NF.mp4','20001019_123000_NF.mp4','20001019_123000_NR.mp4'):
            shutil.copy2(self.video,self.root/name)
        shutil.copy2(REGISTRY,self.root/'offence_slugs.tsv')
        fields=['status','date','video','paired_video','candidate_time','suspected_plate','plate_read','plate_frames',
                'plate_confidence','suspected_violation','evidence_frames','confidence','best_screenshot_time','notes',
                'first_occurrence_time','confirmation_source','confirmed_at']
        records=[
            dict(status='confirmed',date='2000-10-19',video='20001019_123000_NR.mp4',
                 paired_video='20001019_123000_NF.mp4',candidate_time='00:13.0',
                 suspected_plate='TST1001K (user explicitly confirmed)',plate_read='T S T 1 0 0 1 K',
                 plate_frames='NR original frames 414-432',plate_confidence='high',
                 suspected_violation='park_dbl_yel',evidence_frames='NR original full frames',confidence='high',
                 best_screenshot_time='00:13.0',notes='User explicit plate confirmation after paired camera link',
                 first_occurrence_time='00:09.0',confirmation_source='user_explicit'),
            dict(status='confirmed',date='2000-10-19',video='20001019_123000_NF.mp4',
                 paired_video='20001019_123000_NR.mp4',candidate_time='00:15.0',
                 suspected_plate='TST1002H (visual verified)',plate_read='T S T 1 0 0 2 H',
                 plate_frames='NF original frames 456-474',plate_confidence='high',
                 suspected_violation='park_dbl_yel',evidence_frames='NF original full frames',confidence='high',
                 best_screenshot_time='00:15.8',notes='Verified original frames',
                 first_occurrence_time='00:15.0',confirmation_source='visual_verified')]
        fields.append('review_json')
        for r in records: structured(r)
        self.write_rows('candidates.tsv',fields,records)
        self.write_rows('driving_violations_report.txt',
            ['incident_index','date','filenames','violation','first occurrence in the video','screenshot name'],[
            dict(incident_index='1_i1',date='2000-10-20',filenames='20001020_1_i1_TST1003E_front.mp4',
                 violation='park_dbl_yel',**{'first occurrence in the video':'00:55.0'},
                 **{'screenshot name':'20001020_1_i1_TST1003E_park_dbl_yel.jpg'})])

    def tearDown(self):
        self.tmp.cleanup()

    def write_rows(self,name,cols,records):
        with (self.root/name).open('w',encoding='utf-8',newline='') as f:
            wr=csv.DictWriter(f,fieldnames=cols,delimiter='\t',lineterminator='\n')
            wr.writeheader();wr.writerows(records)

    def run_cli(self,*args,success=True):
        cp=subprocess.run([sys.executable,str(SCRIPT),*args,'--workspace',str(self.root)],
                          text=True,capture_output=True)
        if success:self.assertEqual(cp.returncode,0,cp.stderr)
        else:self.assertNotEqual(cp.returncode,0,cp.stdout)
        return cp

    def finalized(self):
        return self.run_cli('finalize','--set','20001019_123000')

    def test_plate_check_needs_no_workspace(self):
        for plate, code in [("tst 1001 k", 0), ("TST1001B", 1)]:
            result = subprocess.run([sys.executable, SCRIPT, "verify-plate", "--plate", plate],
                                    cwd=self.root, text=True, capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual(json.loads(result.stdout)["valid"], code == 0)

    def test_two_incidents_and_idempotency(self):
        self.run_cli('review')
        with (self.root/'review_manifest.tsv').open() as f:
            manifest=list(csv.DictReader(f,delimiter='\t'))
        self.assertEqual(len(manifest),3)
        self.assertEqual(sum(bool(r['paired_video']) for r in manifest),2)
        first=json.loads(self.finalized().stdout)
        self.assertEqual(first['created_assets'],6)
        self.assertNotIn('drive_commit_pending',first)
        with (self.root/'driving_violations_report.txt').open() as f:
            rows=list(csv.DictReader(f,delimiter='\t'))
        self.assertEqual(len(rows),3)
        oct19=[r for r in rows if r['date']=='2000-10-19']
        self.assertEqual([r['incident_index'] for r in oct19],['2_i1','2_i2'])
        self.assertIn('TST1001K',oct19[0]['filenames'])
        self.assertIn('TST1002H',oct19[1]['filenames'])
        self.assertEqual(oct19[0]['first occurrence in the video'],'00:09.0')
        self.assertEqual(len([x for x in self.root.glob('20001019_2_i*') if x.is_file()]),6)
        report_before=(self.root/'driving_violations_report.txt').read_bytes()
        second=json.loads(self.finalized().stdout)
        self.assertEqual(second['created_assets'],0)
        self.assertEqual(second['reused_assets'],6)
        self.assertFalse(second['report_changed'])
        self.assertEqual(report_before,(self.root/'driving_violations_report.txt').read_bytes())
        result=json.loads(self.run_cli('validate','--set','20001019_123000').stdout)
        self.assertEqual(result['local'],'passed')
        self.assertNotIn('drive',result)
        self.assertCountEqual(result['assets'],[p.name for p in self.root.glob('20001019_2_i*')])

    def test_new_speed_note_needs_working_and_published_note_can_be_reused(self):
        path = self.root / "candidates.tsv"
        with path.open() as f:
            reader = csv.DictReader(f, delimiter="\t")
            fields, rows = reader.fieldnames, list(reader)
        row = rows[0]
        row.update(suspected_violation="road_hog", notes="speed_working=calculated")
        structured(row)
        self.write_rows(path.name, fields, [row])
        note = self.root / "20001019_2_i1_TST1001K_road_hog.md"
        note.write_text("43.2 km/h", encoding="utf-8")
        rejected = self.run_cli("finalize", "--set", "20001019_123000", success=False)
        self.assertIn("requires measurement inputs", rejected.stderr)
        working = self.root / "20001019_123000_TST1001K_speed.json"
        segment = dict(kind="markings", clip=row["video"], subject="target", pitch_m=12,
                       crossings_s=[11, 11.5, 12], landmarks="Rear tyre at dash start",
                       source="Nominal B1", uncertainty="Pitch unmeasured")
        working.write_text(json.dumps(dict(plate="TST1001K", context="Fixture", limit="Fixture",
                                           segments=[segment])))
        valid_inputs = working.read_text()
        working.write_text(valid_inputs.replace("[11, 11.5, 12]", "[11, 11.51, 12]"))
        rejected = self.run_cli("finalize", "--set", "20001019_123000", success=False)
        self.assertIn("does not identify a distinct original frame", rejected.stderr)
        working.write_text(valid_inputs)
        self.finalized()
        content = note.read_bytes()
        self.assertIn(b"86.4", content)
        working.unlink()
        self.finalized()
        self.assertEqual(note.read_bytes(), content)
        self.run_cli("validate", "--set", "20001019_123000")

    def test_source_catalog_orders_sets_even_when_only_one_is_staged(self):
        (self.root/'20001019_121000_NF.mp4').unlink()
        sources=['20001019_121000_NF.mp4','20001019_123000_NF.mp4','20001019_123000_NR.mp4']
        (self.root/'source_catalog.json').write_text(json.dumps(dict(schema_version=1,sources=sources)))
        reviewed=json.loads(self.run_cli('review').stdout)
        self.assertEqual(reviewed['source_count'],3)
        result=json.loads(self.finalized().stdout)
        self.assertEqual(result['incidents'],2)
        with (self.root/'driving_violations_report.txt').open() as f:
            rows=list(csv.DictReader(f,delimiter='\t'))
        self.assertEqual([r['incident_index'] for r in rows if r['date']=='2000-10-19'],
                         ['2_i1','2_i2'])
        self.assertFalse((self.root/'20001019_121000_NF.mp4').exists())

    def test_only_one_plate_does_not_drop_other_report_rows(self):
        self.finalized()
        one=json.loads(self.run_cli('finalize','--set','20001019_123000','--plate','TST1002H').stdout)
        self.assertEqual(one['incidents'],1)
        self.assertEqual(one['reused_assets'],3)
        handoff=json.loads((self.root/'traffic_outputs.json').read_text())
        self.assertEqual(handoff['plate'],'TST1002H')
        self.assertEqual(len(handoff['assets']),3)
        self.assertTrue(all('TST1002H' in entry['name'] for entry in handoff['assets']))
        with (self.root/'driving_violations_report.txt').open() as f:
            rows=list(csv.DictReader(f,delimiter='\t'))
        self.assertEqual(len(rows),3)
        self.assertIn('TST1001K',next(r for r in rows if r['incident_index']=='2_i1')['filenames'])
        ok=self.run_cli('validate','--set','20001019_123000','--plate','TST1002H')
        self.assertEqual(json.loads(ok.stdout)['local'],'passed')

    def test_reject_cropped_final_screenshot(self):
        self.finalized()
        path=self.root/'20001019_2_i2_TST1002H_park_dbl_yel.jpg'
        cropped=self.root/'cropped.jpg'
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-i',str(path),
                        '-vf','scale=200:120','-y',str(cropped)],check=True)
        shutil.copyfile(cropped,path)
        self.run_cli('validate','--set','20001019_123000',success=False)

    def test_no_confirmation_from_checksum_only(self):
        with (self.root/'candidates.tsv').open(newline='') as f:
            rd=csv.DictReader(f,delimiter='\t');fields=rd.fieldnames;rows=list(rd)
        rows[0].update(status='needs_user_review',plate_confidence='medium',confidence='medium',
                       suspected_plate='TST1001K (user selected, not confirmed)',notes='6/9 uncertain')
        self.write_rows('candidates.tsv',fields,rows)
        args=('confirm','--video','20001019_123000_NR.mp4','--plate','TST1001K',
              '--vehicle-link-evidence','NR 414-432 same van as NF 270')
        self.run_cli(*args,success=False)
        self.run_cli(*args,'--user-confirmed','--first-occurrence','00:09.0')
        with (self.root/'candidates.tsv').open() as f:
            new=list(csv.DictReader(f,delimiter='\t'))
        self.assertEqual(new[0]['status'],'needs_user_review')
        self.assertEqual(new[0]['confidence'],'medium')
        self.assertEqual(new[0]['plate_confidence'],'high')
        self.assertEqual(new[0]['confirmation_source'],'user_explicit')
        self.assertNotIn('6/9 uncertain',new[0]['notes'])
        self.assertIn('6/9 uncertain',(self.root/'review_events.tsv').read_text())

    def test_same_size_corrupt_copy_is_not_reused(self):
        self.finalized()
        path=self.root/'20001019_2_i2_TST1002H_front.mp4'
        with path.open('r+b') as f:
            f.seek(100)
            original=f.read(1)
            self.assertTrue(original)
            f.seek(100)
            f.write(bytes([original[0] ^ 1]))
        self.run_cli('finalize','--set','20001019_123000',success=False)
        self.run_cli('validate','--set','20001019_123000',success=False)

    def test_missing_asset_and_bad_plate_fail(self):
        self.finalized()
        (self.root/'20001019_2_i2_TST1002H_front.mp4').unlink()
        self.run_cli('validate','--set','20001019_123000',success=False)
        with (self.root/'candidates.tsv').open() as f:
            rd=csv.DictReader(f,delimiter='\t');fields=rd.fieldnames;rows=list(rd)
        rows[0]['suspected_plate']='TST1001B invalid'
        self.write_rows('candidates.tsv',fields,rows)
        self.run_cli('finalize','--set','20001019_123000',success=False)

    def edit_candidate(self, index=0, **changes):
        with (self.root/'candidates.tsv').open(newline='') as f:
            rd=csv.DictReader(f,delimiter='\t');fields=list(rd.fieldnames);rows=list(rd)
        fields.extend(k for k in changes if k not in fields)
        rows[index].update(changes)
        structured(rows[index])
        self.write_rows('candidates.tsv',fields,rows)

    def test_separate_earlier_plate_photo_and_idempotency(self):
        self.edit_candidate(best_screenshot_video='20001019_123000_NF.mp4',
                            best_screenshot_time='10.0',
                            plate_screenshot_video='20001019_123000_NR.mp4',
                            plate_screenshot_time='1.0')
        result=json.loads(self.finalized().stdout)
        self.assertEqual(result['created_assets'],7)
        with (self.root/'driving_violations_report.txt').open() as f:
            row=next(r for r in csv.DictReader(f,delimiter='\t') if r['incident_index']=='2_i1')
        expected=['20001019_2_i1_TST1001K_park_dbl_yel.jpg','20001019_2_i1_TST1001K_plate.jpg']
        self.assertEqual(row['screenshot name'].split('; '),expected)
        self.assertEqual(row['first occurrence in the video'],'00:09.0')
        self.assertNotEqual((self.root/expected[0]).read_bytes(),(self.root/expected[1]).read_bytes())
        plan=json.loads((self.root/'traffic_outputs.json').read_text())
        for name in expected:
            entry=next(x for x in plan['assets'] if x['name']==name)
            self.assertEqual(set(entry),{'name','operation','bytes','sha256'})
            self.assertEqual(entry['bytes'],(self.root/name).stat().st_size)
            self.assertEqual(entry['sha256'],hashlib.sha256((self.root/name).read_bytes()).hexdigest())
        before=(self.root/'driving_violations_report.txt').read_bytes()
        again=json.loads(self.finalized().stdout)
        self.assertEqual(again['created_assets'],0)
        self.assertEqual(again['reused_assets'],7)
        self.assertEqual(before,(self.root/'driving_violations_report.txt').read_bytes())
        self.run_cli('validate','--set','20001019_123000')
        (self.root/expected[1]).unlink()
        self.run_cli('validate','--set','20001019_123000',success=False)

    def test_duplicate_source_frame_produces_one_photo(self):
        self.edit_candidate(plate_screenshot_video='20001019_123000_NR.mp4',
                            plate_screenshot_time='00:13.0')
        result=json.loads(self.finalized().stdout)
        self.assertEqual(result['created_assets'],6)
        self.assertFalse((self.root/'20001019_2_i1_TST1001K_plate.jpg').exists())
        self.run_cli('validate','--set','20001019_123000')

    def test_plate_photo_support_clip_must_be_retained(self):
        support='20001019_123100_NR.mp4'
        shutil.copy2(self.video,self.root/support)
        self.edit_candidate(plate_screenshot_video=support,plate_screenshot_time='2.0')
        failure=self.run_cli('finalize','--set','20001019_123000',success=False)
        self.assertIn('support_videos',failure.stderr)
        self.edit_candidate(support_videos=support)
        self.finalized()
        with (self.root/'driving_violations_report.txt').open() as f:
            row=next(r for r in csv.DictReader(f,delimiter='\t') if r['incident_index']=='2_i1')
        self.assertTrue(row['filenames'].endswith('TST1001K_rear2.mp4'))
        self.assertTrue(row['screenshot name'].endswith('TST1001K_plate.jpg'))
        self.run_cli('validate','--set','20001019_123000')

    def test_incomplete_plate_anchor_and_unconfirmed_incident_fail(self):
        self.edit_candidate(plate_screenshot_video='20001019_123000_NR.mp4')
        failure=self.run_cli('finalize','--set','20001019_123000',success=False)
        self.assertIn('both video and time',failure.stderr)
        self.edit_candidate(plate_screenshot_time='1.0',status='needs_user_review',
                            plate_confidence='medium')
        result=json.loads(self.finalized().stdout)
        self.assertEqual(result['incidents'],1)
        self.assertFalse(list(self.root.glob('*TST1001K*.jpg')))

    def test_reversed_photo_order_and_cropped_plate_rejected(self):
        self.edit_candidate(plate_screenshot_video='20001019_123000_NR.mp4',
                            plate_screenshot_time='1.0')
        self.finalized()
        with (self.root/'driving_violations_report.txt').open(newline='') as f:
            rd=csv.DictReader(f,delimiter='\t');fields=rd.fieldnames;rows=list(rd)
        row=next(r for r in rows if r['incident_index']=='2_i1')
        row['screenshot name']='; '.join(reversed(row['screenshot name'].split('; ')))
        self.write_rows('driving_violations_report.txt',fields,rows)
        self.run_cli('validate','--set','20001019_123000',success=False)
        self.finalized()
        plate=self.root/'20001019_2_i1_TST1001K_plate.jpg'
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-i',str(plate),
                        '-vf','scale=200:120','-y',str(self.root/'cropped.jpg')],check=True)
        shutil.copyfile(self.root/'cropped.jpg',plate)
        self.run_cli('validate','--set','20001019_123000',success=False)

if __name__=="__main__":unittest.main()

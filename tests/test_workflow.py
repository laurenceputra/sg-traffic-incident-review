"""Exercise the entire CLI on generated video. Never treat as real evidence."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from fixtures import make_clip, populate
import traffic as t
import evidence as e

REPORT_FILE = "driving_violations_report.txt"


class Workflow(unittest.TestCase):
    video = "20261201_120000_NF.mp4"
    rear = "20261201_120000_NR.mp4"
    stem = "20261201_120000"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.src = Path(cls.tmp.name) / cls.video
        make_clip(cls.src, seconds=19)

    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        shutil.copyfile(self.src,self.root/self.video)
        self.case = "incident"

    def call(self,cmd,*args):
        fields = ["--case",self.case] if cmd in {"prepare","next","complete"} else []
        args=t.parser().parse_args([cmd,"--workspace",str(self.root),*fields,*args])
        out=io.StringIO()
        with redirect_stdout(out):
            if cmd in ("next","validate"):
                args.func(args)
            else:
                with t.transaction(self.root,cmd):
                    args.func(args)
        return json.loads(out.getvalue())

    def start(self,slug="park_dbl_yel",*opts):
        res=self.call("prepare","--video",self.video,"--at","1","--slug",slug,*opts)
        self.draft=Path(res["draft"])
        d=json.loads(self.draft.read_text())
        if slug=="scan":return d
        return populate(d)

    def put(self,d):
        self.draft.write_text(json.dumps(d))

    def confirm(self):
        self.put(self.start())
        return self.call("complete")

    def test_all_offences_and_each_missing_fact(self):
        _,registry=t.read_tsv(e.RULES.parent/"references/offence_slugs.tsv")
        self.assertEqual(set(e.OFFENCES),{item["slug"] for item in registry})
        self.assertEqual(len(e.OFFENCES),15)
        for slug in e.OFFENCES:
            with self.subTest(slug=slug):
                d=populate(e.template(slug,self.video,1,[self.video]))
                self.assertEqual(e.issues(self.root,d,{self.video}),[])
                for group in ["facts","excluded"]:
                    for key in d[group]:
                        prev=d[group][key]
                        d[group][key]=[]
                        self.assertIn(group+"."+key,e.issues(self.root,d,{self.video}))
                        d[group][key]=prev
                d["reads"]=[d["reads"][0]]*3
                self.assertIn("three distinct original plate frames",e.issues(self.root,d,{self.video}))

    def test_nominal_high_rows_fail_for_every_slug(self):
        for slug in e.OFFENCES:
            with self.subTest(slug=slug):
                row=dict(status="confirmed",date="2026-12-01",video=self.video,confidence="high",
                         plate_confidence="high",plate_frames="x",suspected_violation=slug,
                         suspected_plate="TST1001K",candidate_time="1",best_screenshot_time="2")
                t.write_tsv(self.root/"candidates.tsv",t.COLUMNS,[row])
                with self.assertRaisesRegex(ValueError,"structured"):
                    self.call("finalize","--set",self.stem)
                self.assertFalse((self.root/REPORT_FILE).exists())

    def test_terminal_review_keeps_media_private(self):
        d=self.start()
        d.update(decision="needs_user_review",reason="Which plate digit is visible?",plate="",reads=[])
        self.put(d)
        self.call("complete")
        self.call("complete")
        self.assertEqual(len(t.read_tsv(self.root/"review_events.tsv")[1]),1)
        self.assertFalse((self.root/REPORT_FILE).exists())
        self.assertFalse(list(self.root.glob("*.jpg")))
        handoff=json.loads((self.root/"traffic_outputs.json").read_text())
        self.assertIsNone(handoff["set"])
        self.assertIsNone(handoff["plate"])
        self.assertEqual(handoff["assets"],[])
        self.assertEqual({r["name"] for r in handoff["records"]},
                         {"review_manifest.tsv","review_events.tsv","candidates.tsv","parking_review_audit.tsv"})

    def test_exact_still_retry_and_report_tamper(self):
        d=self.start()
        self.put(d)
        self.assertEqual(self.call("next")["status"],"ready")
        photo=self.root/self.call("complete")["verify_images"][0]
        before=photo.read_bytes()
        d["offence_photo"][1]=3
        self.put(d)
        self.call("complete")
        self.assertNotEqual(before,photo.read_bytes())
        photo.write_bytes(before)
        with self.assertRaisesRegex(ValueError,"Stale"):
            self.call("validate","--set",self.stem)
        self.call("complete")
        report=self.root/REPORT_FILE
        cols,rows=t.read_tsv(report)
        for key,val in [("violation","red_rt"),("first occurrence in the video","59:00.0")]:
            t.write_tsv(report,cols,[{**rows[0],key:val}])
            with self.assertRaisesRegex(ValueError,"Reported offence"):
                self.call("validate","--set",self.stem)

    def test_late_pair(self):
        self.call("review")
        shutil.copyfile(self.src,self.root/self.rear)
        self.call("review")
        rows=t.read_tsv(self.root/"review_manifest.tsv")[1]
        self.assertEqual({x["paired_video"] for x in rows},{self.video,self.rear})
        self.assertEqual({x["status"] for x in rows},{"paired"})

    def test_repeated_plate_separate_windows_and_retry(self):
        self.confirm()
        self.case="later"
        d=self.start()
        d.update(first_s=10,offence_photo=[self.video,12])
        d["facts"]["stationary_sequence"]=[self.video,10,12,"Synthetic second observation"]
        self.put(d)
        self.call("complete")
        self.call("complete")
        self.assertEqual(len(t.read_tsv(self.root/REPORT_FILE)[1]),2)
        self.assertEqual(len(t.read_tsv(self.root/"review_events.tsv")[1]),2)

    def test_two_open_cases_cannot_confirm_the_same_occurrence(self):
        drafts = {}
        for case in ("first", "second"):
            self.case = case
            d = self.start()
            drafts[case] = self.draft, d
            self.put({**d, "decision":"needs_user_review", "plate":"", "reads":[],
                      "reason":"Which plate is visible?"})
            self.call("complete")
        for case, (path, d) in drafts.items():
            self.case = case
            path.write_text(json.dumps(d))
            if case == "first":
                self.call("complete")
            else:
                with self.assertRaisesRegex(ValueError, "Duplicate incident"):
                    self.call("complete")
        self.assertEqual(len(t.read_tsv(self.root/REPORT_FILE)[1]), 1)
        rows = t.read_tsv(self.root/"candidates.tsv")[1]
        self.assertEqual([r["status"] for r in rows], ["confirmed", "needs_user_review"])

    def test_changed_support_source_blocks_refinalization_and_validation(self):
        support = "20261201_115900_NF.mp4"
        src = self.root/support
        shutil.copyfile(self.src, src)
        self.put(self.start("park_dbl_yel", "--support", support))
        self.call("complete")
        # Even a matching replacement evidence copy cannot change the reviewed original.
        data = src.read_bytes()
        src.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        shutil.copyfile(src, next(self.root.glob("*_front2.mp4")))
        for cmd in ("finalize", "validate"):
            with self.subTest(cmd=cmd), self.assertRaisesRegex(ValueError, "Source changed"):
                self.call(cmd, "--set", self.stem)

    def test_speed_mandatory_and_clip_bounds(self):
        d=self.start("road_hog")
        d["speed"]={}
        self.put(d)
        self.assertIn("speed",self.call("next")["next_action"])
        d["speed"]=dict(state="calculated",source_window="Reference source window")
        self.put(d)
        p=self.root/"incident_speed.json"
        seg=dict(kind="direct",clip=self.video,start_s=600,end_s=601,distance_m=20,
                 landmarks="Synthetic points",source="Test survey",uncertainty="Test assumptions")
        doc=dict(plate=d["plate"],context="Test",limit="Test",segments=[seg])
        p.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError,"outside"):
            self.call("complete")
        seg.update(start_s=1,end_s=2)
        p.write_text(json.dumps(doc))
        self.call("complete")
        self.assertIn("72.0",next(self.root.glob("*.md")).read_text())

    def test_calendar(self):
        for day,time,want in [("20261225","120000","inactive"),("20261220","120000","inactive"),
                              ("20261219","073000","active"),("20261219","072959","inactive"),
                              ("20261219","230000","inactive"),("20270809","130000","inactive"),
                              ("20270601","130000","active"),("20300201","130000","calendar_unknown")]:
            self.assertEqual(e.bus_hours(day+"_"+time,0),want)

    def test_scan_without_gaps(self):
        d=self.start("scan")
        d.update(decision="reviewed",reason="Test no incidents")
        self.put(d)
        self.assertEqual(self.call("next")["status"],"incomplete")
        d["windows"]=[dict(video=self.video,start_s=0,end_s=18.75,vehicles="No vehicles",
                         markings="No markings",count=0)]
        self.put(d)
        self.call("complete")
        self.assertEqual(t.read_tsv(self.root/"review_manifest.tsv")[1][0]["status"],"reviewed")

    def test_crossing_requires_independent_reads_after_reply(self):
        d=self.start("park_zebra")
        d.update(confirmation_source="user_explicit", user_confirmation="Simulated user confirms plate")
        originals=d["reads"]
        d["reads"]=[[c,t,"T S T 1 0 ? 1 K"] for c,t,_ in originals]
        self.put(d)
        self.assertIn("park_zebra", self.call("next")["next_action"])
        with self.assertRaisesRegex(ValueError, "independent full original plate"):
            self.call("complete")
        self.assertFalse((self.root/REPORT_FILE).exists())
        d["reads"]=originals
        self.put(d)
        self.assertEqual(self.call("next")["status"], "ready")
        self.assertEqual(self.call("complete")["decision"], "confirmed")

    def test_rollback_and_concurrent_writer(self):
        self.confirm()
        baseline={p:p.read_bytes() for p in t.mutable_files(self.root)}
        with self.assertRaisesRegex(ValueError,"Writer active"):
            with t.transaction(self.root,"complete"):
                t.write_tsv(self.root/REPORT_FILE,t.REPORT,[])
                with t.transaction(self.root,"complete"):
                    self.fail("nested writer")
        self.assertEqual({p:p.read_bytes() for p in t.mutable_files(self.root)},baseline)
        self.assertEqual((self.root/self.video).read_bytes(),self.src.read_bytes())

    def test_all_fifteen_complete_and_validate(self):
        for slug in sorted(e.OFFENCES):
            with self.subTest(slug=slug), tempfile.TemporaryDirectory() as new:
                self.root=Path(new)
                shutil.copyfile(self.src,self.root/self.video)
                d=self.start(slug)
                if slug=="road_hog":
                    seg=dict(kind="markings_count",clip=self.video,subject="target",pitch_m=12,
                        intervals=3,start_bounds_s=[1,1.25],end_bounds_s=[3,3.25],
                        landmarks="Synthetic rear wheel",source="Synthetic B1",uncertainty="Illustrative only")
                    (self.root/"incident_speed.json").write_text(json.dumps(
                        dict(plate=d["plate"],context="Synthetic",limit="Synthetic",segments=[seg])))
                self.put(d)
                self.assertEqual(self.call("next")["status"],"ready")
                result=self.call("complete")
                self.assertEqual(result["decision"],"confirmed")
                self.assertEqual(result["outputs"],"traffic_outputs.json")
                handoff=json.loads((self.root/result["outputs"]).read_text())
                self.assertEqual(handoff["set"],self.stem)
                self.assertIsNone(handoff["plate"])
                checked=self.call("validate","--set",self.stem)
                self.assertEqual(checked["incidents"],1)
                self.assertCountEqual(checked["assets"], [a["name"] for a in handoff["assets"]])
                self.assertEqual(len(checked["assets"]),3 if slug=="road_hog" else 2)
                self.assertEqual(t.read_tsv(self.root/REPORT_FILE)[1][0]["violation"],slug)

    def test_handoff_cycles_and_conflicting_explicit_reads(self):
        names=[self.video,self.rear,"20261201_120100_NR.mp4"]
        for n in names[1:]: shutil.copyfile(self.src,self.root/n)
        d=populate(e.template("park_dbl_yel",self.video,1,names))
        d.update(confirmation_source="user_explicit",user_confirmation="Synthetic confirmation")
        d["reads"][0][2]="T S T 9 0 0 1 K"
        d["handoffs"][names[1]][0]=names[2]
        d["handoffs"][names[2]][0]=names[1]
        problems=e.issues(self.root,d,set(names))
        self.assertIn("conflicting character reads",problems)
        self.assertTrue(any(x.startswith("disconnected") for x in problems))

    def test_partial_replacement_blocked(self):
        self.confirm()
        p=self.root/REPORT_FILE
        cols,rows=t.read_tsv(p)
        extra={**rows[0],"incident_index":"i2","filenames":"20261201_i2_TST1002H_front.mp4"}
        t.write_tsv(p,cols,rows+[extra])
        before=p.read_bytes()
        with self.assertRaisesRegex(ValueError,"Partial replacement"):
            self.call("complete")
        self.assertEqual(p.read_bytes(),before)

    def test_missing_candidate_blocks_scan(self):
        d=self.start("scan")
        d.update(decision="reviewed",reason="Test candidate",windows=[dict(
            video=self.video,start_s=0,end_s=18.75,vehicles="Test car",markings="Road line",
            count=1,case_ids=["unknown"])])
        self.put(d)
        self.assertEqual(self.call("next")["status"],"incomplete")

    def test_busy_workspace_cannot_claim_validated(self):
        with t.transaction(self.root,"complete"):
            proc=subprocess.run([sys.executable,t.__file__,"validate",
                "--workspace",str(self.root)],capture_output=True,text=True)
            self.assertNotEqual(proc.returncode,0)
            self.assertIn("Writer active",proc.stderr)

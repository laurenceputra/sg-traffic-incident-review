"""Synthetic structural inputs only. Never use these data to adjudicate footage."""
import json
import subprocess
from pathlib import Path
import sys
SKILL=Path(__file__).resolve().parents[1]/"skills/singapore-traffic-video-review"
sys.path.insert(0,str(SKILL/"scripts"))
import evidence
from traffic import time_seconds


def make_clip(path, seconds=5):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=s=320x180:r=4", "-t", str(seconds), "-c:v", "mpeg4",
                    str(path)], check=True)


def populate(d, plate="TST1001K"):
    c=d["video"]
    d.update(decision="confirmed",reason="Synthetic test only",offence_confidence="high",plate_confidence="high",
        first_s=1,offence_photo=[c,2],photo_comparison="Combined view is clear",plate=plate,
        confirmation_source="visual_verified",reads=[[c,t," ".join(plate)] for t in [1,1.25,1.5]],
        vehicle_link="Synthetic position continuity",parking_inventory="Synthetic parking inventory",
        camera_reviews={k:"Synthetic camera observation" for k in d["clips"]},
        handoffs={k:[c,1,1,"Synthetic identity cues"] for k in d["clips"] if k!=c})
    for group in ("facts","excluded"):
        for k in d[group]: d[group][k]=[c,1,2,"Synthetic observation "+k]
    if d["slug"]=="road_hog": d["speed"]=dict(state="calculated",source_window="Synthetic window 1-2")
    return d

def structured(r):
    c=r["video"]
    clips=[c,r["paired_video"]]+[s for s in r.get("support_videos","").split(";") if s]
    d=populate(evidence.template(r["suspected_violation"],c,time_seconds(r["candidate_time"]),clips),r["suspected_plate"].split()[0])
    d.update(first_s=time_seconds(r["first_occurrence_time"]),confirmation_source=r["confirmation_source"],
             user_confirmation="Synthetic explicit confirmation",
             offence_photo=[r.get("best_screenshot_video") or c,time_seconds(r["best_screenshot_time"])])
    if r.get("plate_screenshot_video") and r.get("plate_screenshot_time"):
        d["plate_photo"]=[r["plate_screenshot_video"],time_seconds(r["plate_screenshot_time"])]
    r["review_json"]=json.dumps(d)
    r["plate_frames"]=json.dumps(d["reads"])
    r["evidence_frames"]=json.dumps(d["facts"])

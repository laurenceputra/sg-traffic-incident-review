#!/usr/bin/env python3
"""Review local dashcam files and generate verified reports and evidence."""
from __future__ import annotations

import argparse
import evidence
import outputs
from outputs import sha256_file
import tempfile
import contextlib
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict, Counter
from pathlib import Path

SOURCE = re.compile(r"^(\d{8})_(\d{6})_(NF|NR|EF|ER)\.mp4$", re.I)
PLATE = re.compile(r"^([A-Z]{1,3}\d{1,4}[A-Z])\b", re.I)
COLUMNS = ["status", "date", "video", "paired_video", "candidate_time", "suspected_plate",
           "plate_read", "plate_frames", "plate_confidence", "suspected_violation",
           "evidence_frames", "confidence", "best_screenshot_time", "notes",
           "first_occurrence_time", "confirmation_source", "confirmed_at", "best_screenshot_video",
           "support_videos", "plate_screenshot_video", "plate_screenshot_time", "review_json", "case_id", "speed_digest", "source_hashes"]
MANIFEST = ["source_video", "date", "camera", "paired_video", "status", "notes"]
REPORT = ["incident_index", "date", "filenames", "violation",
          "first occurrence in the video", "screenshot name"]
EVENTS = ["timestamp_utc", "event", "date", "video", "plate", "prior_status",
          "new_status", "confirmation_source", "note"]
VALID_STATUS = {"confirmed", "probable", "needs_user_review", "discard", "disregarded"}
SUFFIX = "AZYXUTSRPMLKJHGEDCB"
WEIGHTS = (9, 4, 5, 4, 3, 2)


def fail(message):
    raise ValueError(message)


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def read_tsv(path, required=None):
    if not path.exists():
        return list(required or []), []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        if reader.fieldnames is None:
            fail(f"Empty table: {path}")
        if required and any(x not in reader.fieldnames for x in required):
            fail(f"Missing required columns in {path}")
        return list(reader.fieldnames), list(reader)


def write_tsv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".pending")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, delimiter="\t", lineterminator="\n",
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, path)


def normalize_rows(columns, rows, additions):
    cols = list(dict.fromkeys([*columns, *additions]))
    for r in rows:
        for field in cols:
            r.setdefault(field, "")
    return cols


def source_inventory(root):
    names = outputs.source_names(root, SOURCE)
    entries = []
    for name in names:
        match = SOURCE.fullmatch(name)
        if match:
            date, stamp, camera = match.groups()
            entries.append((name, date, stamp, camera.upper()))
    return sorted(entries, key=lambda x: (x[1], x[2], x[3]))


def groups(inventory):
    """Group near-identical timestamps within a date, never across 10s gaps."""
    result = []
    for name, date, stamp, camera in inventory:
        stamp_dt = dt.datetime.strptime(date + stamp, "%Y%m%d%H%M%S")
        pair = next((g for g in result if g["date"] == date and
                     abs((stamp_dt - g["time"]).total_seconds()) <= 10 and
                     camera not in g["cameras"] and all(k[0]==camera[0] for k in g["cameras"])), None)
        if pair is None:
            pair = {"date": date, "time": stamp_dt, "cameras": {}, "stem": f"{date}_{stamp}"}
            result.append(pair)
        pair["cameras"][camera] = name
    if len({g["stem"] for g in result})!=len(result):
        fail("Ambiguous camera sets share a timestamp. Isolate one recording system.")
    for date in sorted({g["date"] for g in result}):
        same = sorted((g for g in result if g["date"] == date), key=lambda g: g["time"])
        for idx, item in enumerate(same, 1):
            item["set_index"] = idx
            item["set_count"] = len(same)
    return result


def matching_group(candidate, items):
    names = {candidate.get("video", ""), candidate.get("paired_video", "")}
    return next((g for g in items if names.intersection(g["cameras"].values())), None)


def normalize_set(value):
    return value.replace(".mp4", "")[:15] if value else None


def in_scope(g, target):
    return target is None or g["stem"] == target or target in g["cameras"].values()


def review(args):
    root = args.workspace
    inventory = source_inventory(root)
    if not inventory:
        fail("No original MP4 files in workspace (final-named copies are excluded)")
    grouped = groups(inventory)
    path = root / "review_manifest.tsv"
    cols, rows = read_tsv(path, MANIFEST)
    cols = normalize_rows(cols, rows, MANIFEST)
    existing = {r["source_video"]: r for r in rows}
    created = 0
    for g in grouped:
        for camera, name in g["cameras"].items():
            other = next((v for k, v in g["cameras"].items()
                          if (camera in {"NF", "EF"} and k in {"NR", "ER"}) or
                          (camera in {"NR", "ER"} and k in {"NF", "EF"})), "")
            if name in existing:
                if other:
                    existing[name]["paired_video"]=other
                    if existing[name]["status"]=="unpaired": existing[name]["status"]="paired"
                continue
            existing[name] = dict(zip(MANIFEST, [name, g["date"][:4]+"-"+g["date"][4:6]+"-"+g["date"][6:],
                                                      camera, other, "not relevant" if not other else "paired",
                                                      "Inventory only; offence review pending"] ))
            created += 1
    # Inventory status means inspected? Use 'unpaired' where no counterpart.
    for name, row in existing.items():
        if row["notes"] == "Inventory only; offence review pending":
            row["status"] = "unpaired" if not row["paired_video"] else "paired"
    write_tsv(path, cols, list(existing.values()))
    cpath = root / "candidates.tsv"
    ccols, crows = read_tsv(cpath)
    if not cpath.exists():
        write_tsv(cpath, COLUMNS, [])
    else:
        normalize_rows(ccols, crows, COLUMNS)  # preserve existing state without mutation
    outputs.snapshot(root)
    print(json.dumps({"command": "review", "new_sources": created, "source_count": len(inventory),
                      "sets": [{"stem": g["stem"], "index": g["set_index"],
                                "cameras": g["cameras"]} for g in grouped]}))


def plate_checksum(value):
    match = re.fullmatch(r"([A-Z]{1,3})([0-9]{1,4})([A-Z])", value.upper())
    if not match:
        fail(f"Unsupported plate format: {value}")
    prefix, digits, suffix = match.groups()
    prefix = prefix[-2:].rjust(2, "0")
    nums = [ord(c)-64 if c != "0" else 0 for c in prefix] + [int(x) for x in digits.zfill(4)]
    expected = SUFFIX[sum(a*b for a,b in zip(nums, WEIGHTS)) % 19]
    return expected == suffix, expected


def record_event(root, event, row, prior, note):
    path = root / "review_events.tsv"
    cols, rows = read_tsv(path)
    cols = normalize_rows(cols, rows, EVENTS)
    rows.append(dict(zip(EVENTS, [now(), event, row["date"], row["video"],
                                  row["suspected_plate"], prior, row["status"],
                                  row.get("confirmation_source", ""), note])))
    write_tsv(path, cols, rows)


def confirm(args):
    root = args.workspace
    valid, expected = plate_checksum(args.plate)
    if not valid:
        fail(f"Plate {args.plate} checksum fails (expected final letter {expected})")
    cols, rows = read_tsv(root / "candidates.tsv", COLUMNS[:14])
    cols = normalize_rows(cols, rows, COLUMNS)
    found = [r for r in rows if r["video"] == args.video and
             (r["suspected_plate"].upper().startswith(args.plate.upper()) or
              r.get("status") != "confirmed" and args.candidate_time and
              r["candidate_time"] == args.candidate_time)]
    if len(found) != 1:
        fail(f"Need exactly one candidate matching video + plate/time; found {len(found)}")
    row = found[0]
    if not args.user_confirmed:
        fail("Promotion requires --user-confirmed; do not treat selection/checksum as confirmation")
    if not args.vehicle_link_evidence or not row["plate_frames"] or not row["evidence_frames"]:
        fail("Promotion requires explicit vehicle-link evidence and previously captured plate/offence frames")
    if row.get("confidence") not in ("medium", "high"):
        fail("Offence/vehicle evidence too weak; complete review before promotion")
    prior = row["status"]
    if prior not in {"probable","needs_user_review"}:
        fail("Only an open candidate can be confirmed")
    review_data=json.loads(row.get("review_json") or "{}")
    if not review_data:
        fail("Reopen the case and record structured evidence before confirmation")
    draft_path = None
    if row.get("case_id"):
        # Never let a shortcut edit an unrelated or newer working draft.
        case_args = argparse.Namespace(workspace=root, case=row["case_id"])
        draft_path = packet_path(case_args) / "review.json"
        if not draft_path.is_file():
            fail("Use resume to restore this case before confirming the plate")
        current, _, _ = review_state(case_args)
        if current != review_data:
            fail("The local draft has changed. Reconcile it using next and complete.")
    review_data.update(plate=args.plate.upper(),plate_confidence="high",
                       confirmation_source="user_explicit",user_confirmation=args.vehicle_link_evidence,
                       vehicle_link=args.vehicle_link_evidence)
    if args.first_occurrence:
        review_data["first_s"]=time_seconds(args.first_occurrence)
    deficits=evidence.issues(root,review_data,set(review_data["clips"]))
    row["status"] = "confirmed" if row["confidence"]=="high" and not deficits else "needs_user_review"
    review_data["decision"]=row["status"]
    if draft_path is not None:
        review_data["reason"] = ("Plate explicitly confirmed after source review. "
                                 + args.vehicle_link_evidence)
        if deficits:
            review_data["reason"] += ". Still unresolved: " + ", ".join(deficits)
    row["review_json"]=json.dumps(review_data,separators=(",",":"),sort_keys=True)
    row["suspected_plate"] = args.plate.upper() + " (user explicitly confirmed)"
    row["plate_read"] = " ".join(args.plate.upper()) + " (user-confirmed; visual ambiguity retained in history)"
    row["plate_confidence"] = "high"
    row["confirmation_source"] = "user_explicit"
    row["confirmed_at"] = now()
    if args.first_occurrence:
        time_seconds(args.first_occurrence)
        row["first_occurrence_time"] = args.first_occurrence
    # Move old unresolved instructions into append-only log, leave clean current state.
    old_note = row["notes"]
    row["notes"] = ("Plate confirmed by user after original-frame review; checksum valid; "
                    f"offender link: {args.vehicle_link_evidence}; plate_frames retained. "
                    "Previous uncertainty is preserved in review_events.tsv.")
    if review_data.get("speed"):
        row["notes"] += "; "+speed_text(review_data)
    record_event(root, "confirm", row, prior, old_note + " | " + args.vehicle_link_evidence)
    write_tsv(root / "candidates.tsv", cols, rows)
    outputs.snapshot(root)
    if draft_path is not None:
        outputs.write_json(draft_path, review_data)
    print(json.dumps({"command": "confirm", "plate": args.plate.upper(), "status": row["status"], "missing":deficits,
                      "confirmation_source": "user_explicit"}))


def time_seconds(text):
    if text is None or text == "":
        fail("Timestamp is required")
    value = text.strip()
    if value.startswith("00:") or ":" in value:
        parts = value.split(":")
        if len(parts) == 2:
            return int(parts[0])*60 + float(parts[1])
        if len(parts) == 3:
            return int(parts[0])*3600+int(parts[1])*60+float(parts[2])
        fail(f"Invalid timestamp: {value}")
    return float(value)


def format_mmss(seconds):
    ticks=round(seconds*10)
    return f"{ticks//600:02d}:{ticks%600/10:04.1f}"


def plate_from(row):
    match = PLATE.match(row.get("suspected_plate", "").strip())
    if not match:
        fail(f"No complete plate for confirmed candidate in {row.get('video')}")
    plate = match.group(1).upper()
    if not plate_checksum(plate)[0]:
        fail(f"Confirmed plate checksum invalid: {plate}")
    return plate


def offence_slug(row, allowed):
    slug = (row.get("suspected_violation", "").split() or [""])[0]
    if slug not in allowed:
        fail(f"Unknown/noncanonical offence slug {slug!r} in {row.get('video')}")
    return slug


def registered_slugs(root, explicit):
    p = explicit or root / "offence_slugs.tsv"
    if not p.exists():
        p = Path(__file__).resolve().parent.parent / "references" / "offence_slugs.tsv"
    if not p.exists():
        fail("Missing offence_slugs.tsv in the skill references")
    _, rows = read_tsv(p, ["slug"])
    return {r["slug"] for r in rows}


def candidate_events(root, target):
    all_groups = groups(source_inventory(root))
    if not all_groups:
        fail("No original videos available; use source files in workspace")
    cols, candidates = read_tsv(root / "candidates.tsv", COLUMNS[:14])
    permitted = [r for r in candidates if r["status"] == "confirmed"]
    scoped = []
    for c in permitted:
        g = matching_group(c, all_groups)
        if g and in_scope(g, target):
            if c.get("case_id") and not re.fullmatch("[a-zA-Z0-9_]{1,64}",c["case_id"]): fail("Invalid case ID")
            if not SOURCE.fullmatch(c["video"]) or c["video"] not in g["cameras"].values():
                fail("Primary source does not belong to candidate set")
            if c["confidence"] != "high" or c["plate_confidence"] != "high" or not c["plate_frames"]:
                fail("Confirmed candidate missing high-confidence evidence: " + c["video"])
            scoped.append((c, g))
    if not scoped:
        fail("No confirmed candidates in specified scope")
    return scoped, all_groups


def normalized_time(row):
    return time_seconds(row.get("first_occurrence_time") or row.get("candidate_time"))


def grouped_events(root, target, allowed, only_plate=None):
    scoped, all_groups = candidate_events(root, target)
    by_set = defaultdict(list)
    for c, g in scoped:
        by_set[g["stem"]].append((c, g))
    incidents = []
    for stem, members in by_set.items():
        # Two different open cases can resolve to the same occurrence after a reply.
        occurrences = {(plate_from(c), offence_slug(c, allowed), normalized_time(c)) for c, _ in members}
        case_ids = [c["case_id"] for c, _ in members if c.get("case_id")]
        if len(occurrences) != len(members) or len(set(case_ids)) != len(case_ids):
            fail("Duplicate incident. Combine camera observations in one retained chain.")
        ordered = sorted(members, key=lambda m:(normalized_time(m[0]), plate_from(m[0]),m[0]["suspected_violation"]))
        for i, (c,g) in enumerate(ordered,1):
            incident_index = f'{g["set_index"]}_i{i}' if g["set_count"]>1 else f'i{i}'
            plate=plate_from(c)
            slug=offence_slug(c,allowed)
            base=f'{g["date"]}_{incident_index}_{plate}'
            screenshot=f'{base}_{slug}.jpg'
            file_front=f'{base}_front.mp4'
            file_rear=f'{base}_rear.mp4'
            front=next((f for cam,f in g["cameras"].items() if cam in ("NF","EF")), None)
            rear=next((f for cam,f in g["cameras"].items() if cam in ("NR","ER")), None)
            support_sources=[x.strip() for x in c.get("support_videos", "").split(";") if x.strip()]
            if len(support_sources)!=len(set(support_sources)):
                fail("Duplicate source in support_videos for " + plate)
            support_assets=[]
            side_counts={"front":int(bool(front)),"rear":int(bool(rear))}
            for source in support_sources:
                match=SOURCE.fullmatch(source)
                if not match:
                    fail("Invalid support_videos source filename: " + source)
                side="front" if match.group(3).upper() in ("NF","EF") else "rear"
                side_counts[side]+=1
                slot=side_counts[side]
                suffix=side if slot==1 else f"{side}{slot}"
                support_assets.append((source,f"{base}_{suffix}.mp4"))
            source_set={front,rear}
            source_set.discard(None)
            if source_set.intersection(support_sources):
                fail("support_videos repeats a primary source for " + plate)
            if not front and not rear:
                fail(f"No camera found for {stem}")
            for filename in (screenshot,file_front,file_rear,*[x[1] for x in support_assets]):
                if len(filename)>=50 or "-" in filename:
                    fail(f"LTA asset filename invalid: {filename}")
            best_time=c.get("best_screenshot_time","")
            if not best_time:
                fail("Missing approved screenshot timestamp for " + plate)
            offence_camera=c.get("best_screenshot_video") or c["video"]
            # Still images may use any source retained in the incident's video chain.
            retained_sources=source_set | set(support_sources)
            if offence_camera not in retained_sources:
                fail("Screenshot camera is not retained in incident video evidence: " + offence_camera)
            screenshots=[(screenshot,offence_camera,time_seconds(best_time))]
            plate_camera=c.get("plate_screenshot_video", "").strip()
            plate_time=c.get("plate_screenshot_time", "").strip()
            if bool(plate_camera) != bool(plate_time):
                fail("Separate plate screenshot requires both video and time for " + plate)
            if plate_camera:
                if plate_camera not in retained_sources:
                    fail("Plate screenshot source must be in primary videos or support_videos: " + plate_camera)
                seconds=time_seconds(plate_time)
                if seconds < 0:
                    fail("Plate screenshot time must be nonnegative")
                if (plate_camera,seconds)!=(offence_camera,time_seconds(best_time)):
                    screenshots.append((f'{base}_plate.jpg',plate_camera,seconds))
            for filename,_,_ in screenshots:
                if len(filename)>=50 or "-" in filename:
                    fail("LTA asset filename invalid: " + filename)
            incidents.append({"row":c,"group":g,"index":incident_index,"plate":plate,
                              "slug":slug,"screenshot":screenshot,"best_time":time_seconds(best_time),
                              "screenshots":screenshots,
                              "first_time":normalized_time(c),"front":front,"rear":rear,
                              "front_name":file_front,"rear_name":file_rear,
                              "support_assets":support_assets})
    if only_plate:
        incidents=[inc for inc in incidents if inc["plate"] == only_plate.upper()]
        if not incidents:
            fail("Requested plate is not a confirmed incident in this video set: " + only_plate)
    return sorted(incidents,key=lambda x:(x["group"]["date"], x["group"]["set_index"],x["first_time"])),all_groups


def frame_dimensions(path):
    probe=shutil.which("ffprobe")
    if not probe:
        fail("ffprobe required to validate full-frame screenshot dimensions")
    cp=subprocess.run([probe,"-v","error","-select_streams","v:0",
                       "-show_entries","stream=width,height","-of","csv=p=0",str(path)],
                      capture_output=True,text=True,check=True)
    vals=cp.stdout.strip().splitlines()[0].split(",") if cp.stdout.strip() else []
    if len(vals)!=2:
        fail("Cannot read full-frame dimensions from " + str(path))
    return (int(vals[0]),int(vals[1]))


def extract_original_frame(src, seconds, target):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        fail("ffmpeg not installed; cannot extract full-frame evidence")
    temp=target.with_suffix(".pending.jpg")
    index = evidence.photo_index(src, seconds)
    cmd=[ffmpeg,"-hide_banner","-loglevel","error","-xerror","-y","-i",str(src),
         "-map","0:v:0","-vf",f"select='eq(n,{index})'","-fps_mode","passthrough",
         "-frames:v","1","-q:v","2",str(temp)]
    try:
        subprocess.run(cmd,check=True)
        if not temp.exists() or temp.stat().st_size<1000:
            fail(f"Screenshot extraction failed for {src.name} at {seconds:.3f}s")
        os.replace(temp,target)
    finally:
        if temp.exists():temp.unlink()



def same_media_bytes(one, other):
    return one.stat().st_size == other.stat().st_size and sha256_file(one) == sha256_file(other)


def file_action(root, src, name, created):
    dst=root/name
    if dst.exists():
        if not same_media_bytes(src, dst):
            fail(f"Existing asset differs from source bytes; no overwrite: {name}")
        return "reuse"
    temp=dst.with_suffix(dst.suffix+".pending")
    try:
        shutil.copyfile(src,temp)
        os.replace(temp,dst)
    finally:
        if temp.exists():temp.unlink()
    created.append(dst)
    return "create"


def exact_photo(src,seconds,target,regenerate=False):
    """Compare the chosen source frame, including time changes at unchanged resolution."""
    if target.is_symlink(): fail("Linked screenshot")
    if not target.exists():
        if not regenerate: fail("Missing screenshot")
        extract_original_frame(src,seconds,target)
        return "create"
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        proof=Path(tmp)/"proof.jpg"
        extract_original_frame(src,seconds,proof)
        if same_media_bytes(target,proof): return "reuse"
        if not regenerate: fail("Stale or incorrect full-frame screenshot: "+target.name)
        os.replace(proof,target)
        return "upsert"


def speed_path(root,inc):
    return root / ((inc["row"].get("case_id") or f'{inc["group"]["stem"]}_{inc["plate"]}') + "_speed.json")


def finalize(args):
    root=args.workspace
    allowed=registered_slugs(root,args.slug_registry)
    target=normalize_set(args.set)
    incidents, all_groups=grouped_events(root,target,allowed,args.plate)
    required_sources = {name for inc in incidents for name in
                        (inc["front"], inc["rear"],
                         inc["row"].get("best_screenshot_video") or inc["row"]["video"])
                        if name}
    required_sources.update(source for inc in incidents for source,_ in inc["support_assets"])
    required_sources.update(source for inc in incidents for _,source,_ in inc["screenshots"])
    missing_sources = sorted(name for name in required_sources if not (root/name).is_file())
    if missing_sources:
        fail("Missing local originals for this set or its support clips: " +
             ", ".join(missing_sources))
    report_path=root/"driving_violations_report.txt"
    cols, old=read_tsv(report_path, REPORT)
    old_by_index={(r["date"],r["incident_index"]):r for r in old}
    speed_notes = {}
    source_hashes = {}
    for inc in incidents:
        evidence.guard(root,inc,source_hashes)
        former = old_by_index.get((inc["row"]["date"], inc["index"]))
        if args.plate and former and f'_{inc["plate"]}_' not in former["filenames"]:
            fail("Targeted update would replace another vehicle. Reconcile the affected set before finalization.")
        if "speed_working=calculated" not in inc["row"].get("notes",""):
            continue
        working = speed_path(root,inc)
        note = root / Path(inc["screenshot"]).with_suffix(".md")
        if working.exists():
            if "speed_working=calculated" not in inc["row"].get("notes", ""):
                fail("Record speed_working=calculated in the reviewed candidate before finalizing its estimate")
            from speed_note import render
            speed_notes[note] = render(working, inc, verify_frames=True)
        elif "speed_working=calculated" in inc["row"].get("notes", ""):
            linked_photos = former["screenshot name"].split("; ") if former else []
            if (inc["screenshot"] not in linked_photos or not note.is_file()
                    or not note.read_text(encoding="utf-8").strip() or inc["row"].get("speed_digest")!=sha256_file(note).hex()):
                fail("Calculated speed requires measurement inputs or the verified existing Markdown on an unchanged retry")
            speed_notes[note] = None
    touched=[]
    created=[]
    def row_for(inc):
        camera_files=[inc["front_name"] if inc["front"] else None,
                      inc["rear_name"] if inc["rear"] else None,
                      *[name for _,name in inc["support_assets"]]]
        first=format_mmss(inc["first_time"])
        former=old_by_index.get((inc["row"]["date"],inc["index"]))
        if (former and former["date"]==inc["row"]["date"] and
                inc["plate"] in former["filenames"] and
                not inc["row"].get("first_occurrence_time")):
            # Preserve previously verified earliest occurrence rather than overwriting
            # it with a later plate-identification timestamp.
            first=former["first occurrence in the video"]
        return dict(zip(REPORT,[inc["index"],inc["row"]["date"],"; ".join(filter(None,camera_files)),
                                inc["slug"],first,"; ".join(name for name,_,_ in inc["screenshots"])]))
    try:
        for inc in incidents:
            for src_name,dst_name in ((inc["front"],inc["front_name"]), (inc["rear"],inc["rear_name"]),*inc["support_assets"]):
                if not src_name: continue
                action=file_action(root,root/src_name,dst_name,created)
                touched.append((dst_name,action))
            for filename,camera,seconds in inc["screenshots"]:
                dest=root/filename
                action=exact_photo(root/camera,seconds,dest,True)
                if action=="create": created.append(dest)
                touched.append((filename,action))
        # Preserve rows outside the requested source set/date. Replace only relevant indices.
        # Reconcile only the requested set; leave unrelated reports untouched.
        if args.plate:
            # A targeted single-plate finalization must preserve other incidents in this set.
            changed_keys={(x["row"]["date"],x["index"]) for x in incidents}
            preserved=[r for r in old if (r["date"],r["incident_index"]) not in changed_keys]
        elif target:
            relevant_g=next((g for g in all_groups if in_scope(g,target)),None)
            if not relevant_g:fail("Invalid source set")
            gd=relevant_g["date"]
            relevant_date=f"{gd[:4]}-{gd[4:6]}-{gd[6:]}"
            relevant_prefix=f'{relevant_g["set_index"]}_i' if relevant_g["set_count"]>1 else 'i'
            preserved=[r for r in old if not (r["date"]==relevant_date and
                        r["incident_index"].startswith(relevant_prefix))]
        else:
            # Global operation replaces confirmed rows across active groups, leaves unrelated dates not mirrored.
            dates={inc["row"]["date"] for inc in incidents}
            preserved=[r for r in old if r["date"] not in dates]
        incoming=[row_for(inc) for inc in incidents]
        # Never let a partial mirror erase unrelated cases. Ordered filenames
        # encode the plate even when the record has no explicit plate column.
        def fact(r):
            m=re.match(r"^\d{8}_(?:\d+_)?i\d+_([A-Z0-9]+)_",r["filenames"])
            if not m: fail("Reconcile unrecognized report filename before replacement")
            return r["date"], m[1],r["violation"]
        replaced=[r for r in old if r not in preserved]
        if Counter(map(fact,replaced))-Counter(map(fact,incoming)):
            fail("Partial replacement would drop an existing case. Reconcile the set first.")
        if target:
            for r in preserved:
                if r["date"]==incoming[0]["date"] and ("_i" in r["incident_index"])!=( "_i" in incoming[0]["incident_index"]):
                    fail("Set numbering changed. Reconcile the complete date before continuing.")
        merged=preserved+incoming
        # Duplicate IDs and asset filenames are fatal, even if the user retries.
        if len({(r["date"],r["incident_index"]) for r in merged})!=len(merged):
            fail("Duplicate incident index in merged report")
        merged.sort(key=lambda r:(r["date"],r["incident_index"].split("_i")[0] if "_i" in r["incident_index"] else "0",
                                  time_seconds(r["first occurrence in the video"].split()[0])))
        # Existing report in a partial workspace may reference external assets. Do not pretend local full validation.
        changed = merged != old
        for note, content in speed_notes.items():
            previous = note.read_text(encoding="utf-8") if note.exists() else None
            action = "reuse"
            if content is not None and content != previous:
                pending = note.with_suffix(".md.tmp")
                try:
                    pending.write_text(content, encoding="utf-8")
                    os.replace(pending, note)
                finally:
                    pending.unlink(missing_ok=True)
                action = "upsert" if previous is not None else "create"
                if previous is None:
                    created.append(note)
            touched.append((note.name, action))
        if speed_notes:
            file=root/"candidates.tsv"
            fields,rows=read_tsv(file)
            fields=normalize_rows(fields,rows,COLUMNS)
            for inc in incidents:
                note=(root/inc["screenshot"]).with_suffix(".md")
                if note in speed_notes:
                    for r in rows:
                        if all(r.get(k,"")==inc["row"].get(k,"") for k in ("video","suspected_plate","suspected_violation","first_occurrence_time","case_id")):
                            r["speed_digest"]=sha256_file(note).hex()
            write_tsv(file,fields,rows)
        if changed:
            write_tsv(report_path, REPORT, merged)
        outputs.snapshot(root, touched, changed, target=target, plate=args.plate)
        print(json.dumps({"command":"finalize","incidents":len(incidents),"created_assets":sum(a=="create" for _,a in touched),
                          "reused_assets":sum(a=="reuse" for _,a in touched),"report_changed":changed,
                          "outputs":outputs.MANIFEST,"assets":touched}))
    except Exception:
        for p in created:
            if p.exists():p.unlink()
        raise


def validate(args):
    root=args.workspace
    target=normalize_set(args.set)
    cols,rows=read_tsv(root/"driving_violations_report.txt",REPORT)
    if not rows:fail("Canonical report missing or empty")
    allowed=registered_slugs(root,args.slug_registry)
    incidents,all_groups=grouped_events(root,target,allowed,args.plate)
    report_by_key={(r["date"],r["incident_index"]):r for r in rows}
    if len(report_by_key)!=len(rows):fail("Duplicate report rows")
    expected_files=set()
    source_hashes = {}
    for inc in incidents:
        r=report_by_key.get((inc["row"]["date"],inc["index"]))
        if not r:fail("Confirmed incident missing from report: " + inc["plate"])
        evidence.guard(root,inc,source_hashes)
        if r["violation"]!=inc["slug"] or r["first occurrence in the video"]!=format_mmss(inc["first_time"]):
            fail("Reported offence or time differs from verified candidate")
        if "speed_working=calculated" in inc["row"].get("notes", ""):
            note = (root / inc["screenshot"]).with_suffix(".md")
            if not note.is_file() or not note.read_text(encoding="utf-8").strip():
                fail("Missing local speed-working Markdown: " + note.name)
            expected_files.add(note.name)
            if sha256_file(note).hex()!=inc["row"].get("speed_digest"):
                fail("Speed note changed after finalization")
            if speed_path(root,inc).exists():
                from speed_note import render
                if render(speed_path(root,inc),inc,verify_frames=True)!=note.read_text(encoding="utf-8"):
                    fail("Speed note no longer matches measurements")
        correct=[name for name,_,_ in inc["screenshots"]]
        listed_screenshots=[x.strip() for x in r["screenshot name"].split(";") if x.strip()]
        if listed_screenshots!=correct:fail("Ordered screenshot list mismatch: "+inc["plate"])
        required=set(x.strip() for x in r["filenames"].split(";") if x.strip())
        listed=[x.strip() for x in r["filenames"].split(";") if x.strip()]
        intended=[x for x in (inc["front_name"] if inc["front"] else None,
                              inc["rear_name"] if inc["rear"] else None,
                              *[name for _,name in inc["support_assets"]]) if x]
        if listed!=intended:fail("Ordered video list mismatch: "+inc["plate"])
        expected_files.update(required | set(correct))
        for name in required | set(correct):
            if len(name)>=50 or "-" in name:fail("Invalid LTA filename: "+name)
            p=root/name
            if not p.exists() or p.stat().st_size<1000:fail("Missing/empty local asset: "+name)
        for name,original_camera,seconds in inc["screenshots"]:
            exact_photo(root/original_camera,seconds,root/name)
            if frame_dimensions(root/name)!=frame_dimensions(root/original_camera):
                fail("Final screenshot is cropped/resized, not original full-frame: "+name)
        for name,source in ((inc["front_name"],inc["front"]),(inc["rear_name"],inc["rear"]),*inc["support_assets"]):
            if source and not same_media_bytes(root/name, root/source):
                fail("Final video differs from untouched source bytes: "+name)
    # Every incident above matched a unique report row. Only remaining rows
    # from fully staged, in-scope sets are errors; catalogs may include other sets.
    unchecked = set(report_by_key) - {(inc["row"]["date"], inc["index"]) for inc in incidents}
    if unchecked and not args.plate:
        for group in all_groups:
            if not in_scope(group, target) or not all((root / name).is_file() for name in group["cameras"].values()):
                continue
            day = group["time"].date().isoformat()
            prefix = f'{group["set_index"]}_i' if group["set_count"] > 1 else 'i'
            if any(date == day and index.startswith(prefix) for date, index in unchecked):
                fail("Report has extra/missing rows for video set: " + group["stem"])
    print(json.dumps({"command":"validate","incidents":len(incidents),"local":"passed",
                      "unchecked_rows":len(unchecked),"assets":sorted(expected_files)}))


AUDIT = ["source_video","window_id","paired_video","start_time","end_time","markings_inventory",
         "vehicles_near_markings","candidate_count","status","reviewer_notes"]


def mutable_files(root):
    return {p for p in root.iterdir()
            if p.name in (*outputs.RECORDS, outputs.MANIFEST) or outputs.ASSET.fullmatch(p.name)}


@contextlib.contextmanager
def transaction(root,command):
    """Serialize local writes, restore replaced records and assets on errors."""
    lock=root/".traffic-writer"
    if lock.exists(): fail("Writer active or interrupted. Reconcile .traffic-writer before retrying.")
    lock.mkdir()
    before=mutable_files(root)
    try:
        for path in before:
            if path.is_symlink() or not path.is_file(): fail("Invalid existing output "+path.name)
            try: os.link(path,lock/path.name)
            except OSError: shutil.copyfile(path,lock/path.name)
        (lock/"baseline.json").write_text(json.dumps(sorted(p.name for p in before)))
    except BaseException:
        shutil.rmtree(lock)
        raise
    try:
        yield
    except BaseException:
        for p in mutable_files(root)-before: p.unlink()
        for p in before: os.replace(lock/p.name,p)
        shutil.rmtree(lock)
        raise
    shutil.rmtree(lock)


def speed_text(d):
    s=d.get("speed")
    if not s: return ""
    return "speed_working="+s["state"]+"; "+(
        "speed_working_reason="+s["reason"] if s["state"]=="unresolved" else s["source_window"])


def packet_path(args):
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,64}",args.case): fail("Invalid case ID")
    folder=args.workspace/".reviews"/args.case
    if folder.resolve()!=folder: fail("Linked review folder")
    return folder


def resume(args):
    """Recover a persisted review after the working directory has been recreated."""
    if packet_path(args).exists():
        fail("A local draft already exists. Reopen it and use next.")
    _, rows = read_tsv(args.workspace / "candidates.tsv", COLUMNS[:14])
    matches = [row for row in rows if row.get("case_id") == args.case]
    if len(matches) != 1:
        fail("Resume requires exactly one stored candidate with this case ID")
    row = matches[0]
    if row.get("status") not in {"needs_user_review", "probable"}:
        fail("Only an open review can be resumed")
    prior = json.loads(row.get("review_json") or "null")
    if not isinstance(prior, dict):
        fail("Missing structured evidence. Reopen the source for a fresh review.")
    clips = prior.get("clips")
    if (prior.get("decision") != row["status"] or prior.get("video") != row["video"]
            or prior.get("slug") not in evidence.OFFENCES or prior["slug"] != row["suspected_violation"]
            or not evidence.number(prior.get("center_s"))
            or time_seconds(row["candidate_time"]) != prior["center_s"]
            or not isinstance(clips, list) or not clips or clips[0] != row["video"]
            or not all(isinstance(c, str) and SOURCE.fullmatch(c) for c in clips)
            or len(set(clips)) != len(clips) or type(prior.get("speed_requested")) is not bool):
        fail("Stored review conflicts with candidate scope. Reconcile the evidence.")
    pair = [row["video"]]
    if row.get("paired_video"):
        pair.append(row["paired_video"])
    support = [x.strip() for x in (row.get("support_videos") or "").split(";") if x.strip()]
    if pair + support != clips:
        fail("Stored camera pair or support chain conflicts with the review")
    args.video, args.slug, args.at = prior["video"], prior["slug"], prior["center_s"]
    args.speed, args.support = prior["speed_requested"], support
    prepare(args, restored=prior, saved_pair=pair, saved_hashes=row.get("source_hashes"))


def prepare(args, *, restored=None, saved_pair=None, saved_hashes=None):
    from media import prepare_packet
    root=args.workspace
    folder=packet_path(args)
    if folder.exists(): fail("Case already exists. Continue with next or select a fresh --case")
    if restored is None:
        _, current = read_tsv(root / "candidates.tsv")
        if any(row.get("case_id") == args.case for row in current):
            fail("Case ID already recorded. Use resume for an open review.")
    inventory=source_inventory(root)
    sets=groups(inventory)
    primary=next((g for g in sets if args.video in g["cameras"].values()),None)
    if not primary: fail("Primary source missing from inventory")
    sources=set(n for n,_,_,_ in inventory)
    if any(n not in sources for n in args.support): fail("Unknown support video")
    cameras=[args.video]+[v for v in primary["cameras"].values() if v!=args.video]
    clips=list(dict.fromkeys(cameras+args.support))
    if not all((root/c).is_file() for c in clips): fail("Provide the full paired and support chain locally")
    if restored is not None and (saved_pair != cameras or clips != restored["clips"]):
        fail("Camera pair or support chain changed. Review the new context.")
    hashes = {c:sha256_file(root/c).hex() for c in clips}
    if saved_hashes and json.loads(saved_hashes) != hashes:
        fail("Source changed since the prior review. Reconcile the original files.")
    n=sets.index(primary)
    nearby=[g["cameras"] for g in sets[max(0,n-1):n+2] if g!=primary and g["date"]==primary["date"]]
    if args.speed and args.slug=="scan": fail("Choose an offence for speed review")
    if args.slug!="scan" and args.at is None: fail("Supply --at in seconds")
    try:
        packet=prepare_packet(root,clips,args.slug,args.at or 0,folder)
        ident=dict(slug=args.slug,video=args.video,center_s=args.at or 0,clips=clips,
                   speed_requested=args.speed or args.slug=="road_hog")
        if restored is not None:
            if any(restored.get(k) != value for k, value in ident.items()):
                fail("Stored review scope changed")
            draft = restored
        elif args.slug=="scan":
            draft=dict(**ident,windows=[],decision="",reason="")
        else:
            draft=evidence.template(args.slug,args.video,args.at,clips)
            draft.update(ident)
        meta=dict(**ident,primary_pair=cameras,stem=primary["stem"],
                  hashes=hashes)
        (folder/"source.json").write_text(json.dumps(meta,indent=2))
        (folder/"review.json").write_text(json.dumps(draft,indent=2)+"\n")
    except BaseException:
        if folder.is_dir(): shutil.rmtree(folder)
        raise
    route=None
    if args.slug!="scan":
        _,registry=read_tsv(Path(__file__).resolve().parents[1]/"references/offence_slugs.tsv")
        route=next(x["checklist_path"] for x in registry if x["slug"]==args.slug)
    print(json.dumps(dict(draft=str(folder/"review.json"),sheets=packet["sheets"],adjacent_sets=nearby,
          restored=restored is not None,
          source_check="matched" if saved_hashes else ("recheck_legacy_originals" if restored else "recorded"),
          checklist=route or "references/offence-discovery.md",speed_method=ident["speed_requested"],
          bus_at_anchor=evidence.bus_hours(args.video,args.at) if args.slug=="full_bus" else None)))


def review_state(args):
    folder=packet_path(args)
    if not (folder / "review.json").is_file():
        fail("Missing draft. Use resume with this case ID for a saved open review.")
    d=json.loads((folder/"review.json").read_text())
    meta=json.loads((folder/"source.json").read_text())
    for field in ("slug","video","center_s","clips","speed_requested"):
        if d.get(field)!=meta[field]: fail("Changed review scope. Prepare a new case.")
    root=args.workspace
    for clip in meta["clips"]:
        if not SOURCE.fullmatch(clip) or sha256_file(root/clip).hex()!=meta["hashes"][clip]:
            fail("Source changed or missing, repeat review")
    decision=d.get("decision")
    scan=d["slug"]=="scan"
    missing=[]
    if scan:
        if decision not in ("reviewed","not relevant"): missing.append("scan decision")
        if not note_field(d,"reason"): missing.append("scan reason")
        windows=d.get("windows",[])
        for c in d["clips"]:
            spans=sorted((w["start_s"],w["end_s"]) for w in windows if w.get("video")==c)
            end=0
            for a,b in spans:
                if a>end+.001 or b<a or a<0 or b>evidence.times(root/c)[-1]+.001:
                    missing.append("gaps or invalid scan window "+c)
                end=max(b,end)
            if not spans or end<evidence.times(root/c)[-1]-.001: missing.append("finish scan "+c)
        _,candidates=read_tsv(root/"candidates.tsv")
        for w in windows:
            ids=w.get("case_ids",[])
            if not isinstance(ids,list) or len(set(ids))!=w.get("count") or len(ids)!=len(set(ids)):
                missing.append("one unique case_ids entry per candidate")
            elif any(not key or not any(r.get("case_id")==key and w.get("video") in
                     [r.get("video"),r.get("paired_video")] for r in candidates) for key in ids):
                missing.append("complete each referenced candidate first")
            if w.get("video") not in d["clips"] or not all(note_field(w,k) for k in ("markings","vehicles")) or type(w.get("count"))!=int or w["count"]<0:
                missing.append("window inventory")
    elif decision not in VALID_STATUS:
        missing.append("decision")
    elif decision=="confirmed":
        missing.extend(evidence.issues(root,d,set(d["clips"]),source_hashes=meta["hashes"]))
        if not PLATE.fullmatch(d["plate"]) or not plate_checksum(d["plate"])[0]:
            missing.append("verify full plate and checksum")
        if d.get("speed",{}).get("state")=="calculated":
            from speed_note import render
            path=root/(args.case+"_speed.json")
            if not path.is_file(): missing.append("supply "+path.name)
            else:
                try:
                    render(path,dict(plate=d["plate"],front=d["video"],rear=None,
                           support_assets=[(c,"") for c in d["clips"][1:]]),verify_frames=True)
                except ValueError as ex: missing.append(str(ex))
    else:
        if not note_field(d,"reason"): missing.append("reason or precise unresolved question")
        for c in d["clips"]:
            if not evidence.note(d.get("camera_reviews",{}).get(c)): missing.append("camera_reviews."+c)
        if d["slug"] in evidence.PARK and not note_field(d,"parking_inventory"): missing.append("parking_inventory")
        if d["speed_requested"]:
            speed=d.get("speed",{})
            if speed.get("state")!="calculated" and not (speed.get("state")=="unresolved" and all(note_field(speed,k) for k in ("reason","b1_attempt","landmark_attempt"))):
                missing.append("record target speed review and attempts")
    result={"case":args.case,"status":"incomplete" if missing else "ready","missing":missing,
            "next_action":missing[0] if missing else "complete"}
    return d,meta,result


def note_field(d,k):
    return evidence.note(d.get(k))


def next_step(args):
    _,_,result=review_state(args)
    print(json.dumps(result))


def audit(root,d,meta,case):
    if d["slug"] not in evidence.PARK|{"scan"}: return
    path=next((root/n for n in outputs.AUDITS if (root/n).exists()),root/outputs.AUDITS[0])
    cols,rows=read_tsv(path)
    cols=normalize_rows(cols,rows,AUDIT)
    audit_rows=d.get("windows") if d["slug"]=="scan" else [
        dict(video=d["video"],start_s=d.get("first_s") if d.get("first_s") is not None else d["center_s"],
             end_s=max([d["center_s"],d.get("first_s") or 0]+[v[2] for v in d.get("facts",{}).values() if len(v)==4]),
             markings=d["slug"]+" "+d["parking_inventory"],vehicles=d["parking_inventory"],
             count=int(d["decision"] not in ("discard","disregarded")))]
    for i,w in enumerate(audit_rows):
        key=f"{case}_{i}"
        values=[w["video"],key,next((c for c in meta["primary_pair"] if c!=w["video"]),""),
                w["start_s"],w["end_s"],w["markings"],w["vehicles"],w["count"],"reviewed",d.get("reason","")]
        row=next((x for x in rows if x.get("window_id")==key),None)
        if row is None:
            row={}
            rows.append(row)
        row.update(dict(zip(AUDIT,values)))
    write_tsv(path,cols,rows)


def complete(args):
    root=args.workspace
    d,meta,result=review_state(args)
    if result["missing"]: fail(json.dumps(result))
    args.set=meta["stem"]
    args.plate=None
    args.slug_registry=None
    scan=d["slug"]=="scan"
    confirmed=d["decision"]=="confirmed"
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        review(args)
        path=root/"review_manifest.tsv"
        cols,manifest=read_tsv(path,MANIFEST)
        actual={r["source_video"]:r for r in manifest}
        if any(c not in actual for c in d["clips"]): fail("Refresh sources before completion")
        observed_pair=actual[d["video"]].get("paired_video")
        if observed_pair and observed_pair not in meta["primary_pair"]: fail("New camera, prepare and inspect the pair")
        for c in d["clips"]:
            m=actual[c]
            if scan: m["status"]="reviewed"
            if m["notes"]=="Inventory only; offence review pending": m["notes"]=""
            tag=("scan " if scan else "targeted ")+args.case
            if tag not in m["notes"].split("; "): m["notes"]=(m["notes"]+"; "+tag).strip("; ")
        write_tsv(path,cols,manifest)
        audit(root,d,meta,args.case)
        cols,rows=read_tsv(root/"candidates.tsv",COLUMNS[:14])
        cols=normalize_rows(cols,rows,COLUMNS)
        video=d["video"]
        day=dt.datetime.strptime(video[:8],"%Y%m%d").date().isoformat()
        row=dict(date=day,video=video,paired_video=observed_pair or "",status=d["decision"],
                 suspected_plate=d.get("plate",""),confirmation_source=d.get("confirmation_source",""))
        if not scan:
            old=[x for x in rows if x.get("case_id")==args.case]
            if len(old)>1: fail("Duplicate case ID")
            base=old[0] if old else None
            if base and (base["video"]!=video or base["suspected_violation"]!=d["slug"]):
                fail("Case ID belongs to another incident")
            if base and base["status"]=="confirmed" and (
                    not confirmed or plate_from(base)!=d["plate"] or normalized_time(base)!=d.get("first_s")):
                fail("Confirmed identity or ordering changed. Reconcile the set using corrections.md first")
            if not base and any(x["video"]==video and x["suspected_violation"]==d["slug"] and
                x["suspected_plate"].split(" ")[0]==d["plate"] and d["plate"] and
                normalized_time(x)==(d.get("first_s") if d.get("first_s") is not None else d["center_s"]) for x in rows):
                fail("Already recorded. Reconcile the existing case first")
            photo=d.get("offence_photo") or ["",None]
            plate_photo=d.get("plate_photo") or ["",None]
            row.update(case_id=args.case,candidate_time=d["center_s"],first_occurrence_time=d.get("first_s"),
                suspected_violation=d["slug"],confidence=d.get("offence_confidence",""),
                plate_confidence=d.get("plate_confidence",""),plate_read=" ".join(d.get("plate","")),
                plate_frames=json.dumps(d.get("reads",[])),evidence_frames=json.dumps(d.get("facts",{})),
                best_screenshot_video=photo[0],best_screenshot_time=photo[1],
                plate_screenshot_video=plate_photo[0],plate_screenshot_time=plate_photo[1],
                support_videos="; ".join(c for c in d["clips"] if c not in meta["primary_pair"]),
                notes="; ".join(x for x in [d.get("reason"),d.get("vehicle_link"),speed_text(d)] if x),
                confirmed_at=((base or {}).get("confirmed_at") or now()) if confirmed else "",
                source_hashes=json.dumps(meta["hashes"],sort_keys=True),
                review_json=json.dumps(d,separators=(",",":"),sort_keys=True))
            if not base or base.get("review_json")!=row["review_json"]:
                prior=base["status"] if base else ""
                record_event(root,"review",row,prior,args.case+" "+json.dumps({"previous":base,"reason":d.get("reason")}))
            if base: base.update(row)
            else: rows.append(row)
            write_tsv(root/"candidates.tsv",cols,rows)
        else:
            ident=args.case+" "+hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()
            if not any(x.get("note")==ident for x in read_tsv(root/"review_events.tsv")[1]):
                record_event(root,"scan",row,"",ident)
        if confirmed:
            finalize(args)
            validate(args)
        else:
            outputs.snapshot(root)
    result=json.loads((root/outputs.MANIFEST).read_text())
    print(json.dumps(dict(case=args.case,decision=d["decision"],local="passed",
        verify_images=[a["name"] for a in result["assets"] if a["name"].endswith(".jpg")],
        outputs=outputs.MANIFEST,reason=d.get("reason",""))))


def add_workflow(sub):
    for command,func in [("prepare",prepare),("resume",resume),("next",next_step),("complete",complete)]:
        p=sub.add_parser(command)
        p.set_defaults(func=func)
        p.add_argument("--workspace",type=Path,required=True)
        p.add_argument("--case",required=True,help="Stable local ID for this incident")
        if command=="prepare":
            p.add_argument("--video",required=True)
            p.add_argument("--slug",required=True,choices=[*evidence.OFFENCES,"scan"])
            p.add_argument("--at",type=float)
            p.add_argument("--speed",action="store_true")
            p.add_argument("--support",action="append",default=[])



def parser():
    root=argparse.ArgumentParser(description=__doc__)
    sub=root.add_subparsers(dest="command",required=True)
    for name,func in (("review",review),("confirm",confirm),("finalize",finalize),("validate",validate)):
        p=sub.add_parser(name)
        p.add_argument("--workspace",type=Path,default=Path("."))
        if name in ("finalize","validate"):
            p.add_argument("--set",help="Original video set stem, e.g. 20001019_123000")
            p.add_argument("--plate",help="Optional single confirmed plate; preserves other report rows")
            p.add_argument("--slug-registry",type=Path)
        if name=="confirm":
            p.add_argument("--video",required=True)
            p.add_argument("--plate",required=True)
            p.add_argument("--candidate-time")
            p.add_argument("--first-occurrence")
            p.add_argument("--user-confirmed",action="store_true")
            p.add_argument("--vehicle-link-evidence",required=True)
        p.set_defaults(func=func)
    check = sub.add_parser("verify-plate", help="Check a supplied plate suffix without reviewing footage")
    check.add_argument("--plate", required=True)
    add_workflow(sub)
    return root


def main():
    args=parser().parse_args()
    try:
        if args.command == "verify-plate":
            plate = re.sub(r"\s", "", args.plate.upper())
            valid, expected = plate_checksum(plate)
            print(json.dumps(dict(plate=plate, expected_suffix=expected, valid=valid)))
            if not valid:
                sys.exit(1)
            return
        args.workspace=args.workspace.resolve()
        if not args.workspace.is_dir(): fail("Choose an existing isolated workspace")
        if args.command in {"next","validate"} and (args.workspace/".traffic-writer").exists():
            fail("Writer active or interrupted. Verify a stable workspace before reading.")
        if args.command in {"next","validate"}:
            args.func(args)
        else:
            with transaction(args.workspace,args.command):
                args.func(args)
    except (ValueError,OSError,TypeError,AttributeError,KeyError,IndexError,subprocess.CalledProcessError) as exc:
        print(json.dumps({"error":str(exc)}),file=sys.stderr)
        sys.exit(2)


if __name__=="__main__":
    main()

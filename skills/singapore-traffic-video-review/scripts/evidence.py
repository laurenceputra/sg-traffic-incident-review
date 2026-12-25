"""One validation contract for review prompts, finalization and local validation."""
import json
import math
import datetime as dt
from pathlib import Path
from media import source_info
from bisect import bisect_left, bisect_right
from outputs import sha256_file

RULES = Path(__file__).resolve().parents[1] / "rules"
OFFENCES = json.loads((RULES/"offences.json").read_text())
SG = json.loads((RULES/"singapore.json").read_text())
PARK = {s for s in OFFENCES if s.startswith(("park_", "stop_")) or s=="ill_park"}


def bus_hours(video, seconds):
    stamp = dt.datetime.strptime(video[:15], "%Y%m%d_%H%M%S") + dt.timedelta(seconds=seconds)
    rule = SG["full_bus"]
    days = SG["holidays"].get(str(stamp.year))
    if stamp.weekday() not in rule["days"] or not rule["start"] <= stamp.strftime("%H:%M") < rule["end"]:
        return "inactive"
    if days is None:
        return "calendar_unknown"
    return "inactive" if stamp.strftime("%m-%d") in days else "active"


def number(t):
    return type(t) in (float, int) and math.isfinite(t) and t >= 0


def note(x):
    return isinstance(x, str) and len(x.strip()) >= 6 and x.strip().lower() not in (
        "unknown","unclear","pending","unverified","placeholder","not sure","not visible")


def times(path):
    return source_info(path)[0]


def native_index(pts, t):
    """Match a native PTS, allowing millisecond-rounded labels."""
    i = bisect_left(pts, t)
    if i and (i == len(pts) or t - pts[i-1] <= pts[i] - t):
        i -= 1
    return i if abs(pts[i] - t) <= 0.00051 else None


def photo_index(path, t):
    pts = times(path)
    i = native_index(pts, t)
    # Legacy photo times between frames select the next presented frame.
    return bisect_left(pts, t) if i is None else i


def spans_frames(path, start, end):
    pts = times(path)
    return bisect_right(pts, end) - bisect_left(pts, start) >= 2


def within(root, retained, name, t):
    return (isinstance(name, str) and name in retained and number(t)
            and times(root/name)[0] - 0.00051 <= t <= times(root/name)[-1] + 0.00051)


def template(slug, video, center, clips):
    yes,no = OFFENCES[slug]
    return dict(slug=slug, video=video, center_s=center, clips=clips,
                decision="", reason="", offence_confidence="", plate_confidence="",
                first_s=None, offence_photo=[video,None], plate_photo=[],
                photo_comparison="", plate="", confirmation_source="", user_confirmation="",
                reads=[], vehicle_link="", camera_reviews={c:"" for c in clips}, handoffs={},
                facts={k:[] for k in yes}, excluded={k:[] for k in no},
                speed={}, parking_inventory="", speed_requested=False)


def issues(root, d, retained, check_reads=True, source_hashes=None):
    """Return actionable failures in review order. Input is untrusted local JSON."""
    slug = d.get("slug")
    video = d.get("video")
    if slug not in OFFENCES or video not in retained:
        return ["registered offence and retained primary video"]
    missing = []
    if d.get("offence_confidence")!="high":
        missing.append("high offence confidence")
    if not within(root,retained,video,d.get("first_s")):
        missing.append("first_s within primary source")
    elif slug == "full_bus":
        state = bus_hours(video,d["first_s"])
        if state!="active":
            missing.append("full_bus "+state)
    if slug in PARK and not note(d.get("parking_inventory")):
        missing.append("parking_inventory")
    for c in sorted(retained):
        if not note(d.get("camera_reviews",{}).get(c)):
            missing.append("camera_reviews."+c)
        if c != video:
            h=d.get("handoffs",{}).get(c)
            if not (isinstance(h,list) and len(h)==4 and h[0] in retained and h[0]!=c
                    and within(root,retained,h[0],h[1]) and within(root,retained,c,h[2]) and note(h[3])):
                missing.append("handoffs."+c)
    for c in retained:
        current,seen=c,set()
        while current!=video:
            if current in seen:
                missing.append("disconnected handoff chain "+c)
                break
            seen.add(current)
            edge=d.get("handoffs",{}).get(current)
            if not isinstance(edge,list) or not edge or not isinstance(edge[0],str): break
            current=edge[0]
    for section, keys in zip(("facts","excluded"),OFFENCES[slug]):
        for key in keys:
            v = d.get(section,{}).get(key)
            if not (isinstance(v,list) and len(v)==4 and within(root,retained,v[0],v[1])
                    and within(root,retained,v[0],v[2]) and v[2]>=v[1] and note(v[3])
                    and (not key.endswith("_sequence") or spans_frames(root/v[0],v[1],v[2]))):
                missing.append(section+"."+key)
    if not note(d.get("vehicle_link")):
        missing.append("vehicle_link")
    for key in ("offence_photo","plate_photo"):
        v=d.get(key)
        if key=="plate_photo" and v==[]:
            continue
        if not (isinstance(v,list) and len(v)==2 and within(root,retained,v[0],v[1])):
            missing.append(key)
    if not note(d.get("photo_comparison")):
        missing.append("photo_comparison")
    if slug=="road_hog" or d.get("speed_requested") or d.get("speed"):
        s=d.get("speed") or {}
        if s.get("state")=="unresolved":
            for field in ["b1_attempt","landmark_attempt","reason"] + (["user_speed_anchor"] if slug=="road_hog" else []):
                if not note(s.get(field)): missing.append("speed."+field)
        elif s.get("state")!="calculated" or not note(s.get("source_window")):
            missing.append("speed.state and source_window, or unresolved attempts")
    if not check_reads:
        return missing
    if d.get("plate_confidence")!="high" or not d.get("plate"):
        missing.append("high plate confidence")
    mode = d.get("confirmation_source")
    if mode not in ("visual_verified","user_explicit"):
        missing.append("confirmation_source")
    if mode=="user_explicit" and not note(d.get("user_confirmation")):
        missing.append("user_confirmation")
    if source_hashes is None:
        source_hashes = {}
    unique=set()
    full_reads=set()
    for row in d.get("reads",[]):
        if not (isinstance(row,list) and len(row)==3 and within(root,retained,row[0],row[1])
                and isinstance(row[2],str) and row[2].strip()
                and (index := native_index(times(root/row[0]),row[1])) is not None):
            missing.append("reads native PTS and spaced characters")
            break
        observed=row[2].split()
        if (len(observed)!=len(d["plate"]) or
            any(x!=y and not (mode=="user_explicit" and x=="?") for x,y in zip(observed,d["plate"]))):
            missing.append("conflicting character reads")
        clip = row[0]
        if clip not in source_hashes:
            source_hashes[clip] = sha256_file(root/clip).hex()
        frame = (source_hashes[clip], index)
        unique.add(frame)
        if observed == list(d["plate"]):
            full_reads.add(frame)
    if len(unique)<3:
        missing.append("three distinct original plate frames")
    # The crossing checklist requires independent plate readings even when
    # a user supplies the location, parked state or a proposed registration.
    if slug=="park_zebra" and len(d["plate"])>6 and len(full_reads)<3:
        missing.append("park_zebra requires three independent full original plate reads")
    return missing


def guard(root, inc, source_hashes):
    r=inc["row"]
    retained={s for s in (inc["front"],inc["rear"]) if s}
    retained.update(s for s,_ in inc["support_assets"])
    if not r.get("review_json"):
        raise ValueError("Missing structured review_json. Reopen the source evidence before finalization.")
    if r.get("source_hashes"):
        # Share source reads across incidents in this operation only.
        for clip in retained:
            if clip not in source_hashes:
                source_hashes[clip] = sha256_file(root / clip).hex()
        if json.loads(r["source_hashes"]) != {c: source_hashes[c] for c in retained}:
            raise ValueError("Source changed since review. Recheck the original footage.")
    d=json.loads(r["review_json"])
    if not isinstance(d,dict):
        raise ValueError("Expected review object")
    missing=issues(root,d,retained,source_hashes=source_hashes)
    if missing:
        raise ValueError("Incomplete evidence: "+", ".join(missing))
    expected=[d["offence_photo"]]
    if d["plate_photo"] and d["plate_photo"]!=expected[0]: expected.append(d["plate_photo"])
    if (d["slug"]!=inc["slug"] or d["video"]!=r["video"] or d["plate"]!=inc["plate"]
            or d.get("decision")!="confirmed" or set(d["clips"])!=retained
            or d["confirmation_source"]!=r.get("confirmation_source")
            or r.get("plate_read","").split()[:len(inc["plate"])]!=list(inc["plate"])
            or not r.get("evidence_frames","").strip() or not r.get("first_occurrence_time")
            or json.loads(r["plate_frames"])!=d["reads"] or json.loads(r["evidence_frames"])!=d["facts"]
            or inc["first_time"]!=d["first_s"] or r["date"]!=dt.datetime.strptime(r["video"][:8],"%Y%m%d").date().isoformat()
            or [[c,t] for _,c,t in inc["screenshots"]]!=expected):
        raise ValueError("Candidate fields disagree with reviewed evidence or photo selection")
    speed=d.get("speed") or {}
    if speed:
        state=speed["state"]
        if r["notes"].count("speed_working=")!=1:
            raise ValueError("Contradictory speed states")
        if ("speed_working="+state) not in r["notes"].split("; ") or (
                state=="unresolved" and "speed_working_reason="+speed["reason"] not in r["notes"]):
            raise ValueError("Missing or conflicting speed state")
    elif "speed_working=" in r["notes"]:
        raise ValueError("Missing speed review")
    return d

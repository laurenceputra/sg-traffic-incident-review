"""Prepare local-only review material. Every label refers to an original frame.

Examples:
  media.py scan --video front.mp4 --video rear.mp4 --out review
  media.py burst --video clip.mp4 --start 1 --end 3 --step .1 --out review
  media.py native --video clip.mp4 --start 1 --end 3 --out review
  media.py rank --video clip.mp4 --start 1 --end 3 --box 70 100 180 55 --out review

A box is x, y, width, height in unrotated source pixels. To track a moving plate
supply --boxes JSON mapping zero-based frame indices to measured boxes instead.
No OCR, upscaling, image repair or automatic confirmation. A ranking is a review
order only. Never use these labelled sheets or crops as final evidence.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
from bisect import bisect_left, bisect_right
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat

TILE = (384, 216)
COLUMNS, ROWS = 4, 3
PER_PAGE = COLUMNS * ROWS
STAMP = re.compile(r"^(\d{8}_\d{6})_[NE][FR]\.mp4$", re.I)


@lru_cache(maxsize=32)
def _probe(path, size, mtime_ns, inode):
    # Decode frame timestamps, not packet order or a constant-rate approximation.
    result = subprocess.check_output([
        "ffprobe", "-v", "error", "-threads", "2", "-select_streams", "v:0",
        "-show_frames", "-show_entries", "frame=best_effort_timestamp_time,width,height",
        "-of", "json", str(path)])
    frames = json.loads(result).get("frames", [])
    if not frames or any("best_effort_timestamp_time" not in f for f in frames):
        raise ValueError(f"No complete native frame timebase in {path.name}")
    times = tuple(float(f["best_effort_timestamp_time"]) for f in frames)
    if (not all(map(math.isfinite, times)) or
            any(b <= a for a, b in zip(times, times[1:]))):
        raise ValueError(f"Nonmonotonic or invalid frame times in {path.name}")
    dimensions = {(int(f["width"]), int(f["height"])) for f in frames}
    if len(dimensions) != 1:
        raise ValueError(f"Changing resolution in {path.name}")
    return times, dimensions.pop()


def source_info(path):
    path = Path(path).resolve(strict=True)
    stat = path.stat()
    return _probe(path, stat.st_size, stat.st_mtime_ns, stat.st_ino)


def native_times(path):
    """Return zero-based frame-index to original presentation timestamp in seconds."""
    return list(source_info(path)[0])


def _select(times, start, end, step):
    if not (math.isfinite(start) and math.isfinite(end) and 0 <= start <= end):
        raise ValueError("Expected a nonnegative, ordered time window")
    if step is not None and (not math.isfinite(step) or step <= 0):
        raise ValueError("Step must be positive")
    first, stop = bisect_left(times, start), bisect_right(times, end)
    if first >= stop:
        raise ValueError("No original frames in this window")
    if step is None:
        return list(range(first, stop))
    # Group native timestamps into sampling buckets. Never emit two views of
    # one original frame as independent reads. Include the final boundary.
    indices = []
    previous = None
    for i in range(first, stop):
        bucket = math.floor((times[i] - start + 1e-7) / step)
        if bucket != previous:
            indices.append(i)
            previous = bucket
    if indices[-1] != stop - 1:
        indices.append(stop - 1)
    return indices


def _decode(path, indices, dimensions, small):
    # One pass per clip. -fps_mode passthrough keeps variable-frame-rate clips
    # aligned with the exact ffprobe frame indices used on the sheets.
    if len(indices) == indices[-1] - indices[0] + 1:
        expression = f"between(n,{indices[0]},{indices[-1]})"
    else:
        expression = "+".join(f"eq(n,{i})" for i in indices)
    filters = [f"select='{expression}'"]
    width, height = dimensions
    if small:
        width, height = TILE
        filters += [f"scale={width}:{height}:force_original_aspect_ratio=decrease",
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2", "setsar=1"]
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-threads", "2",
           "-noautorotate", "-i", str(path.resolve()), "-map", "0:v:0",
           "-filter_threads", "1", "-vf", ",".join(filters),
           "-frames:v", str(len(indices)), "-fps_mode", "passthrough",
           "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            for idx in indices:
                raw = proc.stdout.read(width * height * 3)
                if len(raw) != width * height * 3:
                    raise ValueError(f"Native frame {idx} could not be extracted from {path.name}")
                yield idx, Image.frombytes("RGB", (width, height), raw)
        finally:
            proc.stdout.close()
    if proc.returncode != 0:
        raise ValueError(f"Frame extraction failed for {path.name}")


def _quality(image, box, aspect=None):
    if (not isinstance(box, (list, tuple)) or len(box) != 4
            or any(type(n) is not int for n in box)):
        raise ValueError("Each plate box requires integer x, y, width and height")
    x, y, w, h = box
    if x < 0 or y < 0 or w < 4 or h < 4 or x + w > image.width or y + h > image.height:
        raise ValueError("Plate box is outside the frame or too small")
    gray = image.crop((x, y, x + w, y + h)).convert("L")
    edges = gray.filter(ImageFilter.FIND_EDGES).crop((1, 1, w - 1, h - 1))
    sharpness = ImageStat.Stat(edges).stddev[0]
    contrast = ImageStat.Stat(gray).stddev[0]
    visible = sum(gray.histogram()[6:250]) / (w * h)
    # Aspect agreement is a foreshortening proxy, never a measured angle.
    fit = 1.0
    if aspect is not None:
        if not math.isfinite(aspect) or aspect <= 0:
            raise ValueError("Expected a positive frontal width/height ratio")
        fit = min((w / h) / aspect, aspect / (w / h))
    score = sharpness * math.sqrt(w * h) * fit * (0.5 + visible / 2)
    return {"box": box, "sharpness": round(sharpness, 3), "contrast": round(contrast, 3),
            "pixels": w * h, "aspect_fit": round(fit, 3) if aspect else None,
            "score": round(score, 3)}


def _window(path, out, times, start, end, step, *, full=False, box=None,
            boxes=None, aspect=None):
    dims = source_info(path)[1]
    indices = _select(times, start, end, step)
    if boxes is not None:
        if not isinstance(boxes, dict) or not boxes:
            raise ValueError("Expected boxes keyed by frame index")
        wanted = {str(i) for i in indices}
        if set(boxes) - wanted:
            raise ValueError("A tracked box refers to a frame outside the window")
        indices = [i for i in indices if str(i) in boxes]
    out.mkdir(parents=True, exist_ok=True)
    frames, sheets = [], []
    font = ImageFont.load_default(size=16)
    width, height = TILE
    tile_h = height + 26
    for j, (idx, image) in enumerate(_decode(path, indices, dims, not full)):
        pos = j % PER_PAGE
        if pos == 0:
            count = min(PER_PAGE, len(indices) - j)
            sheet = Image.new("RGB", (min(COLUMNS, count) * width,
                                       math.ceil(count / COLUMNS) * tile_h), "#0c141e")
            draw = ImageDraw.Draw(sheet)
            sheets.append(str(out / f"sheet-{len(sheets) + 1:03}.jpg"))
        row = {"frame": idx, "time_s": times[idx], "sheet": len(sheets), "tile": pos + 1}
        if full:
            dest = out / f"frame-{idx:07}.png"
            image.save(dest, compress_level=1)
            row["image"] = str(dest)
            region = boxes[str(idx)] if boxes is not None else box
            if region is not None:
                row.update(_quality(image, region, aspect))
                x, y, w, h = region
                image = image.crop((x, y, x + w, y + h))
                crop = out / f"crop-{idx:07}.png"
                image.save(crop)
                row["crop"] = str(crop)
            image.thumbnail(TILE)
        x, y = pos % COLUMNS * width, pos // COLUMNS * tile_h
        sheet.paste(image, (x + (width - image.width)//2, y + (height - image.height)//2))
        label = f"{path.stem[:21]}   #{idx}   {times[idx]:.6f}s"
        draw.text((x + 4, y + height + 3), label, font=font, fill="white")
        frames.append(row)
        if pos + 1 == PER_PAGE or j + 1 == len(indices):
            sheet.save(sheets[-1], quality=91, subsampling=0)
    return {"clip": path.name, "start_s": frames[0]["time_s"], "end_s": frames[-1]["time_s"],
            "source_size": list(dims), "count": len(frames), "sheets": sheets, "frames": frames}


def _index(out, entries):
    index = out / "index.json"
    sheets = [s for entry in entries for s in entry["sheets"]]
    packet = {"index": str(index), "sheets": sheets, "clips": entries}
    if "score" in entries[0]["frames"][0]:
        packet["ranked"] = sorted(entries[0]["frames"], key=lambda x: -x["score"])[:5]
    index.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
    return {**packet, "clips": [{k: v for k, v in entry.items() if k != "frames"}
                                for entry in entries]}


def _stamp(name):
    match = STAMP.fullmatch(name)
    return datetime.strptime(match[1], "%Y%m%d_%H%M%S") if match else None


def prepare_packet(root: Path, clips: list[str], slug: str, center: float, out: Path) -> dict:
    """Make review sheets in primary, paired then support order. No source writes."""
    if not clips or len(clips) != len(set(clips)):
        raise ValueError("Supply unique source clips with the primary first")
    root, out = Path(root).resolve(), Path(out).resolve()
    broad = slug in {"road_hog", "scan", "broad", "discovery", "broad_scan"}
    if not broad and (center is None or not math.isfinite(center) or center < 0):
        raise ValueError("Anchor in seconds required for a named incident")
    parking = slug.startswith(("park_", "stop_")) or slug == "ill_park"
    before, after, step = (6, 3, .5) if parking else (4, 4, 1/3)
    entries = []
    primary = _stamp(clips[0])
    for i, name in enumerate(clips):
        path = root / name
        if Path(name).name != name or path.resolve().parent != root:
            raise ValueError("Source must be a bare filename inside workspace")
        times = native_times(path)
        stamp = _stamp(name)
        offset = (stamp - primary).total_seconds() if stamp and primary else None
        anchor = (center or 0) - (offset or 0)
        start, end, rate = max(0, anchor - before), anchor + after, step
        if not broad and i == 0 and anchor > times[-1] + .5:
            raise ValueError("Incident anchor is outside primary footage")
        if broad or (i > 0 and (offset is None or start > times[-1] or end < times[0])):
            start, end, rate = max(0, times[0]), times[-1], 1.0
        entry = _window(path, out / f"clip-{i + 1:02}", times, start, end, rate)
        entry["filename_offset_s"] = offset
        entries.append(entry)
    return _index(out, entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="mode", required=True)
    for mode in ("scan", "native", "burst", "rank"):
        p = commands.add_parser(mode)
        p.add_argument("--video", type=Path, required=True, action="append" if mode == "scan" else "store")
        p.add_argument("--out", type=Path, required=True)
        if mode != "scan":
            p.add_argument("--start", type=float, required=True)
            p.add_argument("--end", type=float, required=True)
        if mode in ("burst", "rank"):
            p.add_argument("--step", type=float, default=.1)
        if mode == "rank":
            group = p.add_mutually_exclusive_group(required=True)
            group.add_argument("--box", nargs=4, type=int)
            group.add_argument("--boxes", type=Path, help="JSON of frame numbers to boxes, overrides step")
            p.add_argument("--aspect", type=float, help="Frontal plate width / height, optional")
    args = parser.parse_args()
    try:
        out = args.out.resolve()
        if args.mode == "scan":
            if len({v.resolve().parent for v in args.video}) != 1:
                raise ValueError("Scan videos must share one directory")
            packet = prepare_packet(args.video[0].resolve().parent, [v.name for v in args.video], "scan", 0, out)
        else:
            path = args.video.resolve()
            boxes = json.loads(args.boxes.read_text()) if getattr(args, "boxes", None) else None
            entry = _window(path, out / "clip-01", native_times(path), args.start, args.end,
                            None if boxes is not None else getattr(args, "step", None),
                            full=True, box=getattr(args, "box", None), boxes=boxes,
                            aspect=getattr(args, "aspect", None))
            packet = _index(out, [entry])
        print(json.dumps(packet))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

"""Find candidate paint crossings along a reviewed image track. Requires ffmpeg/ffprobe."""
import argparse
from bisect import bisect_right
import json
import math
from pathlib import Path
import statistics
import subprocess

from media import native_times


def track_at(anchors, t):
    i = min(bisect_right([a[0] for a in anchors], t) - 1, len(anchors) - 2)
    t0, x0, y0 = anchors[i]
    t1, x1, y1 = anchors[i + 1]
    f = (t - t0) / (t1 - t0)
    return round(x0 + f * (x1 - x0)), round(y0 + f * (y1 - y0))


def trace(args):
    anchors = json.loads(args.track.read_text())
    if (not isinstance(anchors, list) or len(anchors) < 2 or
        any(not isinstance(a, list) or len(a) != 3 or
            any(type(v) not in (int, float) or not math.isfinite(v) for v in a) for a in anchors)
        or any(b[0] <= a[0] for a, b in zip(anchors, anchors[1:]))):
        raise ValueError("Track needs ordered [clip seconds, divider x, reference y] points")
    width, height = 960, 540
    radius = args.radius
    if not 3 <= radius <= width // 2 or not 0 < args.contrast <= 255:
        raise ValueError("Check the radius and paint contrast")
    times = native_times(args.clip)
    indices = [i for i,t in enumerate(times) if anchors[0][0] <= t <= anchors[-1][0]]
    if len(indices) < 3:
        raise ValueError("Track does not cover enough native frames")
    filt = f"select=between(n\\,{indices[0]}\\,{indices[-1]}),scale={width}:{height},format=gray"
    rows, signals = [], []
    command = ["ffmpeg", "-v", "error", "-i", str(args.clip), "-vf", filt,
               "-frames:v", str(len(indices)), "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
        try:
            for i in indices:
                frame = proc.stdout.read(width * height)
                if len(frame) != width * height:
                    raise ValueError("Decoded frames do not match original timestamps")
                x, y = track_at(anchors, times[i])
                y += args.dy
                if not radius <= x < width-radius or not 1 <= y < height-1:
                    raise ValueError(f"Search band outside the image at frame {i}")
                left, right = x-radius, x+radius+1
                bands = [frame[h*width+left:h*width+right] for h in range(y-1, y+2)]
                strip = bytes(round(sum(triple)/3) for triple in zip(*bands))
                rows.append(strip)
                peak = max(sum(strip[j:j+3])/3 for j in range(len(strip)-2))
                signals.append(peak - statistics.median(strip))
        finally:
            proc.stdout.close()
    if proc.returncode:
        raise ValueError("ffmpeg decoding failed")

    crossings = []
    start = None
    for j, value in enumerate(signals + [0]):
        if value >= args.contrast:
            if start is None:
                start = j
        elif start is not None:
            # Only accept complete pulses with observed road both before and after.
            if start > 0 and j < len(signals):
                half_peak = max(signals[start:j]) / 2
                hit = next(k for k in range(start, j) if signals[k] >= half_peak)
                crossings.append(indices[hit])
            start = None
    if args.trace:
        # Each row is one native frame, brighter pixels are the paint; left margin marks detections.
        marks = set(crossings)
        with args.trace.open("wb") as f:
            f.write(f"P5\n{2*radius+5} {len(rows)}\n255\n".encode())
            for i, row in zip(indices, rows):
                f.write((b"\xff" if i in marks else b"\x00")*4 + row)
    return {"clip":args.clip.name, "trace_first_frame":indices[0],
            "crossing_frames":crossings, "crossings_s":[times[i] for i in crossings]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip", type=Path)
    parser.add_argument("track", type=Path, help="JSON list of [seconds, x, y] at 960 × 540")
    parser.add_argument("--radius", type=int, default=35, help="Horizontal half-width in pixels")
    parser.add_argument("--contrast", type=float, default=28, help="Paint contrast above road")
    parser.add_argument("--dy", type=int, default=0, help="Reference height shift in pixels")
    parser.add_argument("--trace", type=Path, help="Write local PGM strip, one row per decoded frame")
    print(json.dumps(trace(parser.parse_args())))

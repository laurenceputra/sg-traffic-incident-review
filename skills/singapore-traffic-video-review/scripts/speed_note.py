"""Render reproducible interval averages from reviewed measurements."""
from bisect import bisect_right
import json
import math
import re
import unicodedata
from statistics import median


B1_DRAWING = (
    "https://www.lta.gov.sg/content/dam/ltagov/industry_innovations/"
    "industry_matters/development_construction_resources/Street_Work_Proposals/"
    "Standards_and_Specifications/SDRE/SDRE14-8_RMS_1-14_September_2025.pdf#page=2"
)


def police_text(text):
    replacements = str.maketrans({"–": "-", "—": "-", "−": "-", "’": "'", "‘": "'",
                                  "“": '"', "”": '"', "×": "x", "÷": "/", "→": " to ",
                                  "±": "+/-", "≈": "about ", "≤": "<=", "≥": ">="})
    text = unicodedata.normalize("NFKD", text.translate(replacements))
    text = "".join(c for c in text if not unicodedata.combining(c))
    if any(c != "\n" and not " " <= c <= "~" for c in text):
        raise ValueError("Use printable ASCII in the report text; spell out unsupported characters")
    return text


def number(row, key):
    value = row.get(key)
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError(f"Expected a finite number for {key}")
    return value


def detail(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing {key} in speed working")
    return " ".join(value.split())


def marking_span(row):
    times = row.get("crossings_s")
    if not isinstance(times, list) or len(times) < 2 or any(
        type(t) not in (float, int) or not math.isfinite(t) or t < 0 for t in times
    ):
        raise ValueError("Supply at least two native-frame crossing timestamps")
    gaps = [right - left for left, right in zip(times, times[1:])]
    if min(gaps) <= 0:
        raise ValueError("Crossings must be strictly increasing")
    if any(key in row for key in ("intervals", "distance_m", "start_s", "end_s", "end_clip", "clip_offset_s")):
        raise ValueError("Mark one continuous clip using crossings_s and optionally window_s")
    pitch = number(row, "pitch_m")
    if pitch <= 0 or row.get("subject") not in ("target", "camera"):
        raise ValueError("Markings require positive pitch_m and subject target or camera")

    reference = detail(row, "landmarks")
    typical = median(gaps)
    flagged = [times[i + 1] for i, gap in enumerate(gaps)
               if gap < 0.6 * typical or gap > 1.6 * typical]
    if flagged:
        replay = row.get("gap_reviews", [])
        if not isinstance(replay, list):
            raise ValueError("gap_reviews must be a list of replay observations")
        observations = {}
        for review in replay:
            if not isinstance(review, dict):
                raise ValueError("Invalid gap review")
            observations[number(review, "end_s")] = detail(review, "observation")
        for end in flagged:
            if end not in observations:
                raise ValueError(f"Replay the unusual gap ending at {end:g} s before calculating")
            reference += f". Gap ending at {end:g} s reviewed: {observations[end]}"

    start, end = times[0], times[-1]
    window = row.get("window_s")
    if "window_s" in row:
        if not isinstance(window, list) or len(window) != 2 or any(
            type(t) not in (float, int) or not math.isfinite(t) or t < 0 for t in window
        ) or window[1] <= window[0]:
            raise ValueError("window_s must contain increasing nonnegative start and end seconds")
        start, end = max(start, window[0]), min(end, window[1])
        if end <= start:
            raise ValueError("No measured span inside the requested window")
        prefix = "Partial coverage of" if [start, end] != window else "Requested window"
        reference += f". {prefix} {window[0]:g}–{window[1]:g} s"

    def phase(t):
        index = bisect_right(times, t) - 1
        if t == times[index]:
            return index
        return index + (t - times[index]) / gaps[index]

    repeats = phase(end) - phase(start)
    distance = repeats * pitch
    if start not in times or end not in times:
        reference += ". Fractional repeats interpolated between adjacent crossings"
    reference += ". Crossing times (s): " + ", ".join(str(t) for t in times)
    return start, end, f"{repeats:.6g} × {pitch:g} = {distance:.6g}", distance, reference


def bracketed_markings(row):
    intervals = row.get("intervals")
    pitch = number(row, "pitch_m")
    subject = row.get("subject")
    if type(intervals) is not int or intervals < 1 or pitch <= 0 or subject not in ("target", "camera"):
        raise ValueError("Supply counted whole intervals, positive pitch and target or camera subject")
    if any(k in row for k in ("end_clip", "clip_offset_s", "window_s", "crossings_s", "distance_m")):
        raise ValueError("Use one continuous counted stretch per segment")
    def bounds(key):
        pair = row.get(key)
        if not isinstance(pair, list) or len(pair) != 2 or any(
            type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in pair
        ) or pair[1] < pair[0]:
            raise ValueError(f"Invalid endpoint time bracket: {key}")
        return pair
    a, b = bounds("start_bounds_s")
    c, d = bounds("end_bounds_s")
    if c <= b:
        raise ValueError("Endpoint time brackets must be separated")
    distance = intervals * pitch
    shortest, longest = c - b, d - a
    midpoint = (shortest + longest) / 2
    working = (f"{intervals + 1} successive edges give {intervals} intervals. "
               f"{intervals} x {pitch:g} m = {distance:g} m.")
    timing = (f"First edge at {a:g}-{b:g} s. Last edge at {c:g}-{d:g} s.\n"
              f"Shortest: {c:g} - {b:g} = {shortest:g} s.\n"
              f"Longest: {d:g} - {a:g} = {longest:g} s.\n"
              f"Midpoint: ({shortest:g} + {longest:g}) / 2 = {midpoint:g} s.")
    bounds = (f"\nLongest time: {distance:g} / {longest:g} x 3.6 = {3.6*distance/longest:.1f} km/h."
              f"\nShortest time: {distance:g} / {shortest:g} x 3.6 = {3.6*distance/shortest:.1f} km/h."
              "\nThis range reflects crossing-time uncertainty at the assumed spacing.")
    return working, timing, distance, midpoint, bounds


def segment(row, retained):
    kind = detail(row, "kind")
    clip = detail(row, "clip")
    end_clip = row.get("end_clip", clip)
    if clip not in retained or end_clip not in retained:
        raise ValueError("Speed endpoints must belong to retained source clips")
    bounds = ""
    reference = detail(row, "landmarks")
    if kind == "markings_count":
        working, timing, distance, elapsed, bounds = bracketed_markings(row)
    elif kind == "markings":
        start, end, working, distance, reference = marking_span(row)
        working += " m."
        elapsed = end - start
        timing = f"{end:g} - {start:g} = {elapsed:g} s."
    elif kind in ("direct", "camera", "corrected"):
        subject = "camera" if kind == "camera" else "target"
        if row.get("subject", subject) != subject:
            raise ValueError(f"Landmark method {kind} requires subject {subject}")
        if any(key in row for key in ("crossings_s", "pitch_m", "intervals", "window_s")):
            raise ValueError("Use kind markings for divider-based measurements")
        start, end = number(row, "start_s"), number(row, "end_s")
        offset = number(row, "clip_offset_s") if end_clip != clip else 0
        if end_clip == clip and row.get("clip_offset_s", 0) != 0:
            raise ValueError("Single-clip measurements require zero offset")
        distance = number(row, "distance_m")
        if distance <= 0:
            raise ValueError("Landmark distance must be positive")
        working = f"{distance:g}"
        if kind == "corrected":
            geometry, gap = number(row, "geometry_m"), number(row, "gap_change_m")
            distance += geometry + gap
            working += f" {geometry:+g} {gap:+g} = {distance:g}"
        working += " m."
        elapsed = offset + end - start
        if min(start, end) < 0 or elapsed <= 0:
            raise ValueError("Invalid speed measurement times")
        if distance <= 0:
            raise ValueError("Corrected travel must be positive")
        origin = f"{offset:g} + " if clip != end_clip else ""
        timing = f"{origin}{end:g} - {start:g} = {elapsed:g} s."
        if clip != end_clip:
            timing = f"Finish in {end_clip} (clip start offset {offset:g} s). " + timing
    else:
        raise ValueError(f"Unknown speed method {kind}")
    camera = kind == "camera" or row.get("subject") == "camera" and kind.startswith("markings")
    source = detail(row, "source")
    b1 = (kind in ("markings", "markings_count") and row["pitch_m"] == 12
          and re.search(r"\bB1\b", source + " " + reference, re.I) is not None)
    basis = "B1 expressway lane divider: 2 m of paint + 10 m gap = 12 m between matching edges. " if b1 else ""
    mps = distance / elapsed
    subject = "Camera car only" if camera else "Target vehicle"
    lines = [
        f"{subject}, {clip}: estimated average {3.6*mps:.1f} km/h.",
        f"1. Distance. {reference.rstrip('.')}. {basis}{working} Distance source: {source}",
        f"2. Time. {timing}",
        f"3. Speed. {distance:g} m / {elapsed:g} s = {mps:.3f} m/s. "
        f"Convert to km/h (3,600 s per hour / 1,000 m per km): {mps:.3f} x 3.6 = {3.6*mps:.1f} km/h."
        + bounds,
        detail(row, "uncertainty"),
    ]
    return camera, b1, "\n".join(lines)


def render(path, incident, *, verify_frames=False):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("plate") != incident["plate"]:
        raise ValueError("Speed measurement plate does not match candidate")
    rows = data.get("segments")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ValueError("Speed working requires measurement segments")
    retained = {incident["front"], incident["rear"], *(s for s, _ in incident["support_assets"])}
    sections = [segment(row, retained) for row in rows]
    if verify_frames:
        from evidence import times, within
        for row in rows:
            if row["kind"] not in ("markings", "markings_count"):
                for clip, t in [(row["clip"],row["start_s"]),(row.get("end_clip",row["clip"]),row["end_s"])]:
                    if not within(path.parent,retained,clip,t):
                        raise ValueError(f"{clip}: landmark time outside retained footage")
                continue
            clip = row["clip"]
            native = times(path.parent / clip)
            if row["kind"] == "markings_count":
                if row["start_bounds_s"][0] < native[0] or row["end_bounds_s"][1] > native[-1]:
                    raise ValueError(f"{clip}: endpoint bracket outside footage")
                continue
            previous = -1
            for t in row["crossings_s"]:
                i = bisect_right(native, t)
                nearby = range(max(0, i - 1), min(len(native), i + 1))
                frame = min(nearby, key=lambda n: abs(native[n] - t), default=-1)
                # Accept timestamp exports rounded to the nearest millisecond.
                if frame <= previous or abs(native[frame] - t) > 0.00051:
                    raise ValueError(f"{clip}: {t:g} s does not identify a distinct original frame")
                previous = frame
    if sections[0][0]:
        raise ValueError("Lead with a supported target estimate for the relevant window")
    paragraphs = [f'{incident["plate"]} - Speed estimate', detail(data, "context")]
    paragraphs.extend(body for _, _, body in sections)
    paragraphs.append(detail(data, "limit"))
    if any(b1 for _, b1, _ in sections):
        paragraphs.append("LTA drawing RMS1, sheet 8-1, type B1:\n" + B1_DRAWING)
    return police_text("\n\n".join(paragraphs) + "\n")

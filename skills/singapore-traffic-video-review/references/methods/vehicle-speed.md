# Estimate target speed during a specific window

Measure the vehicle's average ground speed during the relevant lane behaviour. Use elapsed time from the original clip. Approximate endpoint brackets suffice for a counted B1 average. Preserve clip names, endpoints, source of each distance, assumptions and uncertainty. Align adjacent clip timebases using their actual start times and continuity, accounting for gaps or overlap.

**Road-hogging review gate:** Perform this method for every `road_hog` candidate before finalization, whether or not the user asks for a number. Do not mark speed unresolved solely because the video has no readable speed/GPS overlay. Assess suitable B1 lane markings first, then fixed target landmarks. Only mark unresolved after recording why the available target references cannot support a calculation. A camera-only estimate is not a target estimate unless the documented geometry and camera-to-target gap corrections are supported.

1. **Lane markings first when suitable.** Identify a regular divider of known type. Choose the B1 method according to the question and what is visible. For a stretch average, use counted intervals (`markings_count`) by default. For an exact time window or a before/after comparison that needs finer timing, go directly to individual crossing frames (`markings`). Either method can stand on its own. Singapore expressway type B1 has nominal 2 m paint plus 10 m gap. Verify the type and uniformity in the actual footage. Split at changes or omit sections with uncertain counts, roadworks or exit markings. Report the as-built pitch assumption. [LTA drawing RMS1, B1](https://www.lta.gov.sg/content/dam/ltagov/industry_innovations/industry_matters/development_construction_resources/Street_Work_Proposals/Standards_and_Specifications/SDRE/SDRE14-8_RMS_1-14_September_2025.pdf)
2. **Fixed landmarks.** Prefer direct target crossings of identifiable poles, trees, bridge centre lines or gantry beams. Measure distance along the carriageway between the actual endpoints. Identify the map source, direction and any inferred match. Separate individual beams and distinguish a sign or map pin from the physical crossing. Use a consistent target point and bracket uncertain crossing frames. A generic planting or lighting standard does not establish site distance. [LTA lamp post coordinates](https://data.gov.sg/datasets/d_ca109de3e83efdd9a10bc5f3dda70a98/view)
3. **Camera timing fallback.** Timing a pole at a repeated screen position initially measures camera movement. Target travel = mapped distance + signed camera-geometry correction + change in the longitudinal camera-to-target gap (end minus start). A closing gap is negative. Account for lateral camera motion, curvature, varying pole setbacks and projection. Record how each correction and bound was estimated. If unsupported, label the interval camera-only and omit it from the target finding.
4. Calculate `km/h = metres × 3.6 / elapsed seconds`. Lead with the target estimate for the clearest offence window, rounded to match the evidence. Check with a second method when available. Label wider journey averages separately. If methods disagree beyond their uncertainty, investigate the landmark fit, frame alignment and pitch before stating a speed.

## Counted B1 average (default)
Replay a continuous stretch at reduced speed. Follow one vehicle and the same edge of successive dashes at rear-wheel road-contact depth on the adjacent divider. A fixed image row measures camera travel. Count each passage by eye, then replay to confirm the count. Ten observed edges span nine complete pitches. Use the longest clear stretch relevant to the behaviour. Split at marking changes, occlusion that breaks the count, or a change of reference. Never infer missing dashes from the cadence.

For the first and last crossings, inspect the original frames using the same dash edge and wheel reference. Record the clip times of the last frame where the edge is clearly ahead of the reference and the first where it is clearly behind. Use those times as the bounds for each crossing. Intermediate crossings only need a verified count. If blur or occlusion widens a bracket, describe what obscures the crossing. If either side cannot be established, use a shorter clear stretch or identifiable fixed landmarks. If the detector disagrees, inspect the sequence visually. For N complete intervals and start [a,b], end [c,d], the average under nominal pitch P is between 3.6NP/(d−a) and 3.6NP/(c−b) km/h. Require c>b. Report rounded bounds and state that actual paint spacing was not surveyed. Use the paired view for a cross-check when available.

Use `kind="markings_count"` in the usual speed worksheet with `clip`, `subject`, `intervals`, `pitch_m`, `start_bounds_s`, `end_bounds_s`, `landmarks`, `source` and `uncertainty`. This is a calculated speed range. Include it in the final speed note.

## Frame-resolved B1 method (optional)
Use this branch for a precisely specified window, finer comparisons or an explicit frame-level request. Record each consecutive same-edge crossing. Replay unusual gaps and document genuine outliers in `gap_reviews` with `end_s` and `observation`.

Use only crossings visible on individual original frames. Never space events by an assumed cadence or round guessed seconds onto a frame grid. For the target, project the visible wheel contact height onto the adjacent divider. At each end of the window, verify that paint actually crosses that reference; keep only the supported span. An uncertainty label cannot qualify an inferred crossing as an observation.

For a moving wheel or divider, open clip frames scaled to 960 × 540. From those images, write a local JSON list of `[clip seconds, divider x at wheel height, wheel contact y]` anchors covering and bracketing the requested interval. Use a fixed y for the recording car. Interpolate the **reference position only**. Run:

```bash
python scripts/marking_trace.py ORIGINAL.mp4 track.json --trace pulses.pgm
```

The finalizer checks that every supplied crossing timestamp matches a distinct frame of the retained source within millisecond rounding. The helper reads original frame timestamps and follows a narrow strip across the divider. Check for a separate paint flash per crossing in the strip (one row per frame), then verify the candidate frames against the video. Adjust anchors or band width if another stripe, vehicle or glare enters. Rerun with positive and negative `--dy` chosen from the wheel-location uncertainty. Record image dimensions, anchors, band settings and range in the worksheet, or equivalent frame/pixel references for manual readings. Keep traces local. If individual crossing times are unstable, check whether replay still supports a continuous count and bounded endpoints at the target. If so, report the counted average over its actual window. If finer timing was requested, state what the broader average leaves unresolved. If the count itself is lost, shorten the stretch or use fixed landmarks. Never infer a missing dash from cadence.

For this frame-resolved calculation, use `kind="markings"` for **both** vehicles. The script derives repeats as crossings minus one, and elapsed time from those same crossings. For an exact requested window, include its bracketing crossings and supply `window_s`. The script interpolates partial repeats and labels any shorter covered span. Never extrapolate across an unseen boundary or fill a missing dash by guesswork.

When the paired view shows usable markings, repeat the camera-car measurement independently for the same time window after checking the clip timebases. Record both results. Rerun the target calculation after moving the wheel reference within its plausible image bounds and report the resulting range in `uncertainty`. Both camera views share the pitch assumption. If signal quality prevents a check, explain why. Investigate disagreement beyond the observed uncertainty, then report a supported range, a shorter span or an unresolved speed.

## Working file for a finalized case

Write one local JSON file named `<case-id>_speed.json` in the review workspace. In the candidate notes include `speed_working=calculated`, the target estimate, the relevant window and source references. The finalizer writes an individual Markdown file with the offence JPG stem. Write the Markdown for direct pasting into the police text box. Use printable ASCII, short paragraphs and no tables. Open with the observed lane behaviour and clip context. For each measured stretch give three steps: distance and its basis, time and its endpoints, then speed in m/s and km/h. For B1, identify the observed divider and wheel reference, name B1 in the distance source, and include the official RMS1 drawing link once. For bracketed crossings show the midpoint and both timing bounds. Keep the uncertainty and limit statements brief. Inspect the rendered text and verify the final file against its recorded hash. Keep measurement JSON local.

Give one segment per reference stretch, most relevant target estimate first. The speeds are calculated by the script. Supply the limit and evidence, interpretation of the lane window, and uncertainties in plain text. Include source links or source/time provenance for each measurement. Example input shape with **illustrative values**:

```json
{
  "plate": "EXAMPLE",
  "context": "Primary clip, 10–12 s. Describe visible lane and traffic conditions.",
  "limit": "Posted limit and where verified.",
  "segments": [
    {"kind":"markings","clip":"example_NF.mp4","subject":"target","crossings_s":[9.9,10.5,11.1,11.7,12.3],"window_s":[10,12],"pitch_m":12,"landmarks":"Rear wheel contact height, lane 1/2 divider, leading paint edge","source":"B1 drawing and footage","uncertainty":"Nominal as-built pitch."}
  ]
}
```

Other kinds: `direct` with `distance_m` for target landmark crossings, `camera` with `distance_m` for camera timing across fixed landmarks, and `corrected` with `distance_m`, signed `geometry_m` and `gap_change_m` for a supported target estimate. Specify how the two corrections were obtained and their plausible ranges in `uncertainty`. For a cross-clip stretch add `end_clip` and `clip_offset_s` (end clip origin relative to start clip origin). Group individual camera spans separately from any full-window target correction.

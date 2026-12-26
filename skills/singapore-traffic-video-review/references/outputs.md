# Local report and evidence files

Each case uses one private run directory and a stable case ID. Keep related cases in the same run when they belong to the same report. Work on copies of the original clips, retaining their exact filenames and bytes.

## Inputs and results

By default the reviewer orders sets using the original filenames in the run. If only a subset is present, an optional `source_catalog.json` can list all original basenames for consistent set numbering. Use `{"schema_version":1,"sources":["20261201_120000_NF.mp4","20261201_120000_NR.mp4"]}` with the actual names. Place the requested originals, camera pair and support clips in the run before review. A catalog cannot substitute for footage.

After `complete`, inspect the returned images at full size. For confirmed cases check the final videos against their originals, the six-column report and any ASCII speed note. Use `scripts/traffic.py validate --workspace RUN --set YYYYMMDD_HHMMSS` for the confirmed set. Use the same `--plate PLATE` filter if finalizing a single vehicle. An unresolved case records its status and missing fact without creating a new report entry or final media.

Without `--set`, `validate` checks for extra report rows in every fully staged source set. With `--plate`, it checks only matching incidents, not set completeness. The `unchecked_rows` count covers report rows outside the validated incidents, including historical dates and unstaged sets. A pass does not certify those rows.

The result file `traffic_outputs.json` describes the latest operation only. Schema version 1 has `records`, `assets`, `set` and `plate`. Each file entry includes its bare `name`, `operation`, size in `bytes` and `sha256`. A records-only operation has an empty asset list and null set and plate. The case history stays in the records. Keep drafts, original clips, contact sheets, measurements and the result file outside the final evidence selection.

## Record and evidence names

The five canonical records are `driving_violations_report.txt`, `candidates.tsv`, `review_manifest.tsv`, `parking_review_audit.tsv` and `review_events.tsv`. Preserve `parking_audit.tsv` if the workspace already uses that spelling. Do not create both.

Preserve the 14 mandatory candidate columns, in order.

```text
status | date | video | paired_video | candidate_time | suspected_plate | plate_read | plate_frames | plate_confidence | suspected_violation | evidence_frames | confidence | best_screenshot_time | notes
```

Preserve additional columns. Use `first_occurrence_time` for the earliest verified event and `best_screenshot_*` for the offence photo. Leave both `plate_screenshot_*` fields empty for a combined photo. Record plate-frame provenance even with a combined photo. Begin `suspected_violation` with the canonical registry slug. Keep the report's six tab-separated columns.

```text
incident_index | date | filenames | violation | first occurrence in the video | screenshot name
```

The screenshot field lists one or two bare JPG names separated by a semicolon and space, offence first. Keep existing one-photo reports valid. List primary front/rear copies followed by each support clip in recorded order. Keep the offence set first and explain an earlier plate-support time in the notes.

| Asset | Filename |
| --- | --- |
| Offence or combined | `[date]_[incident_index]_[plate]_[slug].jpg` |
| Calculated speed | Same stem as the offence JPG with `.md` extension, outside the report photo and video fields |
| Separate plate | `[date]_[incident_index]_[plate]_plate.jpg` |
| Video copies | `[date]_[incident_index]_[plate]_[front or rear][N].mp4` |

Keep names shorter than 50 characters. Use underscores and number additional same-camera clips from 2. Order incidents by earliest offence time within their source set. Use `i1`, `i2` for one set in a day or `1_i1`, `2_i1` for separate sets ordered by original timestamp. Keep one index across the incident chain.

## Interrupted local runs

A normal command failure rolls back local records and evidence. If a process was killed, verify it has stopped before touching `.traffic-writer`. Back up the workspace privately. Compare `baseline.json` and the copies inside that directory against current records and generated files. Restore the previous consistent set or reconcile every change before clearing the marker. Preserve originals, drafts and history.

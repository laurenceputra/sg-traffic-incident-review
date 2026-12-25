---
name: singapore-traffic-video-review
description: Review Singapore dashcam incidents from local originals, check plates and behaviour, resume open cases after user replies, and generate and verify local reports, evidence and speed notes. Use for named incidents, broad scans and corrections.
---

# Singapore traffic video review

Work in a private local run directory outside the code tree. Use Python 3.10+, Pillow 10.1+, FFmpeg and ffprobe 5.1+. Use one agent unless the user requests delegation. If delegated, give each reviewer only the relevant clips and checklist. Keep their work separate. One coordinator checks the originals, writes the records and verifies the result. Preserve original recordings. Never identify owners or submit reports to authorities.

## Choose the case

Treat filename, time, plate and offence shorthand as a request to finish the incident. The supplied plate is a lead. Match the slug and load only the relevant family in [the registry](references/offence_slugs.tsv). For a new slug obtain approval and add the route and checks before use.

- For a scan read [offence discovery](references/offence-discovery.md) and cover each set.
- For a correction or user reply read [corrections](references/methods/corrections.md). Reuse the case ID. If the draft is missing, run `resume` with the saved records and original clips. Never start a duplicate case for a reply.
- For road_hog and requested speed always load [vehicle speed](references/methods/vehicle-speed.md).
- For uncertain plates or frame-by-frame requests load [plate review](references/methods/plate-review.md).

## Prepare or resume

Set `CORE` to the absolute path of this directory, `CLI` to `$CORE/scripts/traffic.py` and `RUN` to the private local folder. Use the original basenames and one stable ID per incident. Keep paired cameras and any support clips together. See [inputs and outputs](references/outputs.md) for partial sets and naming.

```bash
# New incident only. Add --support FILENAME for each extra clip or --speed for optional speed work.
python3 "$CLI" prepare --workspace "$RUN" --case "$ID" --video "$ORIGINAL" --at "$SECONDS_IN_CLIP" --slug "$SLUG"
# Missing local draft for a previously recorded open case only
python3 "$CLI" resume --workspace "$RUN" --case "$ID"
```

For a broad scan use `--slug scan` without `--at`. Inspect sheets, adjacent sets as needed and the originals. If a new case needs additional support, prepare the full chain under a fresh ID before recording it.

## Review and finish

1. Fill `RUN/.reviews/ID/review.json` using [the field guide](references/review.md). Record observations, alternative explanations, source offsets and uncertainty. Verify the applicable official rule for the incident date. Establish first occurrence separately from the strongest offence photo. Compare plate views across the chain and retain a second full-frame image when materially clearer. Read three distinct original plate frames character by character. A checksum is only a consistency check.
2. On confirmation, reopen original frames and verify the vehicle link. Apply the reply only to the resolved fact. Keep earlier uncertainty in history. Finish without another prompt once all required facts are supported.
3. Run `python3 "$CLI" next --workspace "$RUN" --case "$ID"` and resolve the missing checks. If ambiguity remains record `needs_user_review` with one precise question. Use `probable` for weaker support, `discard` for a negative and `disregarded` for an excluded scope. Readiness permits recording the decision. Only confirmed cases with high confidence in both offence and plate produce final evidence.
4. Run `python3 "$CLI" complete --workspace "$RUN" --case "$ID"` for every decision. For an open case, verify the saved candidate and ask only about the unresolved fact. For a confirmed case inspect the exact output JPGs at full size, unmodified video chain, report and any ASCII speed note. Check `traffic_outputs.json` against the [output contract](references/outputs.md). Tell the user which facts remain uncertain and remind them to check the report and evidence before submission. Retain drafts needed for retries. Remove temporary frames only after verification.

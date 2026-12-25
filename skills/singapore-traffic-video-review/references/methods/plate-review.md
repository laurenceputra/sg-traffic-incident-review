# Difficult plates and native frames

## Find the strongest original view

Compare the supplied moment with earlier and later views in the front, rear and support clips. Check visible vehicle features, lane position and timing through each handoff. Mark any break in continuity. The plate must belong to the vehicle shown committing the suspected offence.

For parking, sample from first visibility to closest approach at 1 to 2 fps. For a manoeuvre, start with at least three seconds either side at 2 to 5 fps. Inspect the best two-second windows at 0.1 to 0.2 second intervals. For frame-by-frame requests, use `native` over the useful interval on each available camera. It exports every original frame in the interval.

```bash
python3 "$CORE/scripts/media.py" burst --video "$RUN/$ORIGINAL" --start 11.4 --end 13.4 --step 0.2 --out "$RUN/burst"
python3 "$CORE/scripts/media.py" native --video "$RUN/$ORIGINAL" --start 11.4 --end 13.4 --out "$RUN/native"
python3 "$CLI" verify-plate --plate TST1001K
```

Use the original timestamps in the frame index. Compare full frames, a wider crop showing the vehicle and a tight plate crop. Check glare, blur and angle. A crop or contrast adjustment is a review aid and counts as the same frame. Keep provenance for each view.

## Decide and record

Read three to five distinct originals independently before comparing with the proposed registration. Record each character in `reads`, for example `T S T 1 0 0 1 K`. Mark unknown characters with `?`. Check similar characters and transposed digits against the originals. A checksum mismatch calls for another look. A match cannot supply missing characters.

After five usable frames or the end of the useful interval, save unresolved characters as `needs_user_review`. Ask only for the missing fact. After a reply, follow [corrections](corrections.md) and preserve the original uncertain reads. The [field guide](../review.md) covers the extra checks for long registrations at zebra crossings.

Select the full-resolution offence photo first. Use it alone when the plate is as clear as in the best view. Add a full-frame plate photo when another frame is materially clearer, even if the first is readable. Record both source times separately from the earliest offence. Retain all clips that establish continuity.

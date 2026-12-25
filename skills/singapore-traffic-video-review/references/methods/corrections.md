# Resuming and correcting a case

## After the user answers

1. Match the reply to the original case ID, source, time window, vehicle and pending question. A reply about parking does not confirm a plate. A plate alone does not establish behaviour. If several vehicles are involved, use their separate case IDs.
2. Open the saved `.reviews/ID/review.json`. Follow the recovery procedure below if the draft is missing. Reopen the exact original frames around the event, adjacent sub-second frames and the paired view where available. Check the vehicle link and any competing explanation.
3. Record the specific answer in `user_confirmation` and explain the resolved fact in `reason`. Preserve uncertain characters in `reads`. Use `user_explicit` as the plate confirmation source only for an explicit plate confirmation. Retain `visual_verified` if the plate was verified independently. Update only the facts supported by the reply and source review.
4. Promote `probable` or `needs_user_review` to `confirmed` only when both confidence fields are high and the vehicle, road context, timing, plate, required observations and alternatives are resolved. If evidence conflicts or another fact is missing, record the open decision and ask only about that fact.
5. Run `next` and `complete` with the same workspace and case ID. Finish the [output checks](../outputs.md) immediately once supported. Check that the current candidate is unique, the previous decision remains in `review_events.tsv` and there is only one report row for that occurrence.

## Recover a missing draft

When `.reviews/ID/` is absent, put the original clips, retained support clips and current records back in the run. Run `python3 "$CORE/scripts/traffic.py" resume --workspace "$RUN" --case "$ID"`, where `CORE` is the absolute skill directory. This restores an open case from its structured candidate. Check the source scope, reopen the original frames and rebuild any missing measurement worksheet from verified data. If the scope differs or there is no unique structured match, reconcile and review the affected evidence before changing records. Never turn a blank packet into a confirmation on the strength of the reply alone.

## Correct a finalized case

For a changed photograph with the same identity, source and first occurrence, update the draft and rerun the checks. The finalizer compares selected images with fresh source extractions. Verify both photo roles again and refresh speed notes affected by timing, measurements, plate or filename changes.

For a changed identity, source or ordering, work in an isolated copy of the entire affected set. Archive the prior rows and asset hashes privately. Reconcile all affected rows and filenames across the date, preserving earlier findings in the history. Verify corrected evidence before retiring any obsolete generated file. Never delete an original MP4, unrelated asset or confirmed row merely to bypass validation.

Revalidate the corrected scope. Remove stale temporary references only after retaining source filenames, timestamps and history.

# Changes

## Public preview

- Export evidence photos by original frame index. Older photos that captured a different frame can now fail validation. Recheck the selection against the original, regenerate affected photos and inspect them before publishing.
- Require at least two native frames for sequence observations. Identical copies of one source frame count as one plate read, even under different filenames.
- Check for extra report rows across fully staged sets during unfiltered validation and report how many rows were not checked.
- Exclude superseded evidence from pending transfer plans when incident numbering changes. This does not delete uploaded files.
- Consolidated original frame timing, plate checks and shared test footage generation. Use `traffic.py verify-plate --plate TST1001K` for a checksum check.
- Blocked duplicate confirmations across case IDs, changed originals, contradictory speed subjects and inconsistent Drive checksums.

## 0.3.0-dev · 25 December 2026

- Separated local review and report generation from the optional Google Drive companion. The standalone core accepts original files and an optional versioned catalog. It produces a versioned list of local files and hashes.
- Moved folder checks, storage configuration, transfer planning, locking instructions and readback verification into the companion. Both packages use the same core evidence checks.
- Added recovery of a saved open case using `resume` after temporary drafts are gone. New records include source hashes. Recheck older records against their original footage.
- Synchronized explicit plate confirmations with the open draft and reject conflicting unsaved edits.
- Made the validator enforce the existing three-frame plate requirement for long registrations in zebra-controlled parking cases, including after a user reply.
- Added independent installation tests, cross-session recovery, incomplete handoff rejection, simulated transfers and pending-plan recovery.

## 0.2.0-dev · 25 December 2026

- Added local prepare, next and complete commands, structured evidence and per-offence checks for 15 routes.
- Added time-labelled contact sheets, native frame exports and ranking of manually located plate crops.
- Checked report offence and time, plate confirmation boundaries, target speed inputs, screenshot provenance, late pairs and repeated events.
- Added optional Drive configuration, resumable plans, destination and readback checks, record preservation and local rollback.
- Added a synthetic benchmark, scored sample outputs and offline regression tests.
- Removed personal deployment details and retired legacy PowerShell and lightweight finalizers from the distribution.

Historical TSVs can be inventoried. Reopen and migrate affected historical cases before rebuilding any set whose confirmed rows lack structured evidence. Preserve the originals and full report history.

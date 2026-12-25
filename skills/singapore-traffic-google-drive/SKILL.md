---
name: singapore-traffic-google-drive
description: Stage Singapore dashcam recordings and traffic records from Google Drive, coordinate the local review, and save and verify the resulting records and evidence in Drive. Use when the user or project specifies Google Drive for traffic review, corrections, confirmation or interrupted transfers.
---

# Singapore traffic reports in Google Drive

Use this companion only for the requested Drive work. Install `singapore-traffic-video-review` beside this directory. It owns all decisions, evidence generation and local checks. The authenticated Drive and Docs connectors own file transfers and coordination. Keep the same account throughout. Never alter original recordings, change sharing permissions or submit a report to authorities.

Read [the Drive procedure](references/publish.md) before staging. Use a private run outside the code tree. Keep one coordinator responsible for all shared changes. Delegate review only at the user's request.

1. Resolve the configured folders and coordination document. List all pages, stage the required files and run `scripts/drive.py stage`. For an interrupted transfer, start with recovery in the Drive procedure.
2. Follow the sibling [local review](../singapore-traffic-video-review/SKILL.md) on this run. Use the existing case ID after a reply. Preserve its draft and any pending work. For a request limited to finding or reading files, stop when that request is satisfied.
3. Before shared changes, acquire the writer lock. Refresh the baseline, merge the reviewed changes and rerun staging and local completion as needed. Run `scripts/drive.py plan` immediately after each final local operation, before another case replaces its result file.
4. Transfer only authorized changes. Verify them using a fresh inventory and independent downloads. Require `sync-status` to return `drive_complete: true` and run `validate` for each confirmed scope. Preserve incomplete plans for recovery. Release the lock as described in the procedure.
5. Report the case decision and Drive result separately. A saved question still needs a reply. A confirmed local report with incomplete transfer or verification remains pending in Drive. State what remains and preserve the evidence for retry.

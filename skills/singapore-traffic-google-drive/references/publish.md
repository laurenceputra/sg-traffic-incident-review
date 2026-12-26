# Drive procedure

The [local review](../../singapore-traffic-video-review/SKILL.md) produces and validates files. The companion checks staging, builds the transfer plan and verifies readbacks offline. Use authenticated Drive and Docs connectors for listings, transfers, revision checks and the shared lock. If a required operation is unavailable, keep the local result and report the exact pending step. Never claim a transfer based on a local check.

## 1. Set up and stage

Set `ADAPTER` and `CORE` to the absolute paths of the installed sibling directories `singapore-traffic-google-drive` and `singapore-traffic-video-review`. Use a private working directory `RUN` outside both. Keep credentials out of files. Use the verified project configuration, or copy [the example](../examples/drive.example.json) to `RUN/storage.json` and fill its four distinct IDs.

| Key | Destination |
| --- | --- |
| `source_folder_id` | Original clips |
| `folder_id` | Reports and canonical records |
| `asset_folder_id` | Final photos, videos and speed notes |
| `writer_doc_id` | One native Google Doc used by every writer |

Use IDs throughout. Do not select a similarly named folder. List the three folders separately, including MP4, text and TSV files. Follow every page token even after an empty page. Save one combined, complete JSON inventory at absolute path `INDEX` with a `files` array. Use actual names and metadata, excluding trashed items. Each file needs `name` or `title`, a unique `id`, exact byte `size`, and `parent_ids` or `parents` containing the sole actual folder ID. If folder listings omit parent IDs or sizes, retrieve file metadata by exact ID, requesting parents and size. Verify a single actual parent for each item. Request `sha256Checksum` when available. Keep it as `sha256Checksum` or `sha256_checksum` in the inventory so the companion can compare it with the file bytes. Resolve duplicate names, conflicting IDs and ambiguous parking audit aliases before changing files. A single-source inventory has this shape. Replace the example values with the listed metadata and include every other file.

```json
{"files":[{"name":"20261201_120000_NF.mp4","id":"<file-id>","size":"123456","parent_ids":["<originals-folder-id>"]}]}
```

Download the selected originals, available camera pair, support clips and all existing [canonical records](../../singapore-traffic-video-review/references/outputs.md) by verified ID into `RUN`. Preserve an untouched baseline including IDs, revisions and file hashes. Include previously verified speed notes for any unchanged cases that need them. Leave other original sets in the inventory for numbering. The stage command checks the inventory and available files, then creates `source_catalog.json` with original basenames only.

```bash
DRIVE="$ADAPTER/scripts/drive.py"
LOCAL="$CORE/scripts/traffic.py"
python3 "$DRIVE" stage --workspace "$RUN" --drive-index "$INDEX"
```

## 2. Review outside the lock

Follow the local review instructions using this same run. For a new case, prepare a draft, inspect the original footage, record observations and run `next`. For a user reply, match the existing case ID and open its draft. If its packet is gone, follow [case recovery](../../singapore-traffic-video-review/references/methods/corrections.md). Reopen the original evidence before applying a reply. Preserve the draft and measurement inputs. Do not pass Drive flags to the local commands.

For shared work, do the visual review before taking the lock. Complete the case against the latest records in step 3. If local completion already ran, preserve its results separately and reconcile them against the locked baseline. Do not wait for a human response while holding a lock. Record and verify an unresolved decision, release the lock, then ask just the pending question.

## 3. Lock, refresh and plan

1. Generate a unique ASCII token containing a UUID, UTC start time and source set. Read the first tab and revision of the coordination Doc with `get_document`. Only its final newline means free. Insert the token at index 1 using `batch_update_document` and `write_control.requiredRevisionId` set to that revision. Reread after a timeout or race. Proceed only on an exact token match. Wait if another writer owns the lock.
2. Refresh all inventories under the lock, download the current records and preserve the locked baseline separately. Recheck source IDs and revisions against the reviewed clips. If an original changed, repeat the affected review before proceeding. In a clean staging copy, use these current files and the preserved drafts. Rerun `stage` with the refreshed inventory **before** applying local changes. A missing record may be initialized only when genuinely absent.
3. Merge only the reviewed changes. Match candidates by case ID, original, vehicle, offence and window, including prior identity for corrections. Match manifest rows by source, parking audits by vehicle and window, and history by stable event identity. Keep unrelated rows, headers, pair links and earlier event identities. Stop on unresolved conflicts. If set ordering changed, reconcile affected indices and filenames across the date.
4. For each reviewed case finish locally and immediately plan its transfer. Use the same case ID. The core writes `traffic_outputs.json` for its latest operation. Inspect the exact output photos, media, report rows and speed notes. Run `plan` before the next case changes the output list. Keep any pending plan in this run and archive a private copy before changing it. After evidence validation, the companion reconciles pending asset names against the merged report, retaining referenced assets and their pending speed notes outside the current scope. A records-only run carries pending evidence forward and cannot adopt a changed report while evidence is pending. Replanning never deletes local or remote files.

```bash
python3 "$LOCAL" next --workspace "$RUN" --case "$ID"
# Resolve any missing checks before continuing.
python3 "$LOCAL" complete --workspace "$RUN" --case "$ID"
python3 "$DRIVE" plan --workspace "$RUN" --drive-index "$INDEX"
```

For an already reviewed scope regenerated by `finalize`, run `plan` immediately after that command. Check the destinations, sizes and hashes in `traffic_sync_plan.json`. Compare record rows against the locked baseline. A records-only case adds no final evidence. The plan may also contain pending evidence from earlier confirmed cases. Never interpret such evidence as confirmation of the current case.

## 4. Write and verify

Verify lock ownership again before writes. Transfer only changed, approved plan entries. Write assets first, then changed records, with the report last. Reuse identical existing bytes. Before an update, check the current ID and revision against the locked baseline and write by exact ID with a revision precondition where supported. On conflict refresh and merge again. Reconcile an uncertain response before any create retry.

Never upload original recordings under their source names, private drafts, crops, contact sheets, measurement JSON, configuration, catalogs, inventories or plans. The named final video copies are evidence. If a correction leaves a stale generated asset, verify its replacement and all references first. Retire only the exact obsolete generated ID when authorized. Preserve originals and unrelated files.

Re-list all folders after writing and use that fresh complete `INDEX`. Download **every** planned entry by its verified ID into an empty private `READBACK` directory under its exact bare name. Do not use aliases, links or staged copies. The connector establishes provenance. The companion checks IDs, parents, sizes, freshness and hashes. Verify that changed rows match the reviewed outcome and unrelated rows survived.

```bash
python3 "$DRIVE" sync-status --workspace "$RUN" --drive-index "$INDEX" --readback-dir "$READBACK"
# For each confirmed set, use the same scope and optional --plate filter as finalization.
python3 "$DRIVE" validate --workspace "$RUN" --set "$SET" --drive-index "$INDEX" --readback-dir "$READBACK"
```

Require `drive_complete` to be true even when the status command exits successfully. For records-only changes also verify the saved decision and history. For confirmed cases require successful validation of each scope. A set stem has the form `YYYYMMDD_HHMMSS`. Omit `--set` for an all-sets scope. All readback hashes are mandatory.

## 5. Recover or release

On interruption keep the pending plan, locked baseline, token and destination IDs. Verify ownership and obtain fresh listings and readbacks. Reconcile conflicts before retrying only missing or mismatched items. Do not retarget pending plans. If writes might still be in flight, leave the recovery marker and report the partial state. A recovery operator must establish that the prior writer stopped and reconcile partial changes before releasing an abandoned lock. Elapsed time alone proves nothing.

If an older plan still lists superseded assets after renumbering, archive the plan and rerun `plan` using a validated evidence handoff for the affected set before retrying transfers. If the latest handoff is records-only, regenerate the affected evidence first. Reconcile any files already written to Drive separately as in step 4.

After verification, or after documenting a reconciled partial result and stopping all writes, reread the first tab and revision. Confirm exact ownership. Remove only the token at range `[1, 1 + token length)` using that revision as `requiredRevisionId`. Reread on uncertainty. Never clear another writer's token. Preserve unresolved cases and retry data. After success remove only this run's temporary review files, keeping original sources and required provenance.

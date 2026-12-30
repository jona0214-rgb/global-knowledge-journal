# Scheduled date separation and failure review

## Date policy (KST)

- Daily slot: 23:45 preparation / 00:00 generation gate, always the current KST date frozen at the gate; never a prior missing date.
- Recovery slot: 03:15, only the oldest missing date among the preceding three calendar days. When all are present, skip without model calls. Today is reserved to the daily slot.
- A verified API report already in `report-staging` or main is treated as available. Generation jobs remain serialized. A date is not generated twice merely because it awaits the 07:00 publication gate.
- Calendar-date rotation uses the nearest earlier known report's category and day offset (or nearest later if backfilling before all known dates). A gap retains its intended category and a late backfill does not rewind the latest rotation state.
- A publication can promote multiple newly staged dates; record and check all of them, not simply `public/latest.json`. The shared verification deadline checks catalog identity, HTML and PDF. Actual main push and date-specific Pages confirmation are recorded separately from prepared publication metadata.

## Failure record

For future attempts, read the GitHub Actions job summary or download the corresponding metadata artifact:
- `journal-operation-generation-<run_id>-<attempt>`
- `journal-operation-publication-<run_id>-<attempt>`

Each `attempt.json` captures schedule slot, scheduled date, selected date(s), topic when known, run/attempt and URL, phase, status (generated/staged/skipped/failed/cancelled/published), reason code and human-readable category, exception kind, affected field/source when available, decision timestamp UTC/KST, timestamp basis, step outcomes, and actual API stage usage where available. Python exception time is recorded immediately at the decision to stop; for setup/commit/publication steps, use Actions' completed-at timestamp. If unavailable, do not infer an exact time: record observation time separately. No raw API responses, unpublished report body, keys or document text in the metadata record.

The read-only **Journal Operation Audit** workflow runs at 00:10 KST against the preceding date's midnight cutoff, checks main/staging catalogs, generation history and bounded verified attempt metadata, and summarizes generation, publication and actual Pages visibility (on time, late, missing, or not proven). It also observes failed/cancelled/timed-out main workflow runs, even if the original runner could not save its own attempt log. The observer cannot fabricate a selected date or root cause from a run timestamp alone. Artifacts are retained for 90 days subject to repository limits; no failed content is published or inserted into the report catalog.

The four original date states and existing historical reports are not modified. This development branch does not trigger any report API calls; operation workflows will activate only after main adoption. Check production behavior separately after merge.

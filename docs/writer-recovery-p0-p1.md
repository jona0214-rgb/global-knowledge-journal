# Writer recovery and evidence-first planning — P0/P1 trial

Scope: development branch, baseline main `ff9bfa8f70e2b99a4c8483d7269efb39164cdc52`. No
historical output/report catalog, schedule, model, or source eligibility changes.
No paid OpenAI calls in this development test.

## Observed failure (2026-12-29)

[Run 52428617324](https://github.com/jona0214-rgb/global-knowledge-journal/actions/runs/52428617324), job
162207565471: 25 candidate URLs attempted, 17 originals retrieved, 11 qualified, 6 selected.
Two complete drafts each had all 15 deep-dive paragraphs below the existing 180-character
minimum. Each incurred five repair calls. The whole-review response then failed the literal
passage/section-source binding check. This does not establish that the report's factual
claims were wrong; the old generic message cannot distinguish incorrect reviewer output
from incorrect citations. A third full draft hit the 24,000 output-token cap. No publication.

Recorded totals: 643,980 tokens, including writing 313,992, repair 211,891, whole review
56,809, source assessment 40,238 and search 21,050. The actual sentence/row review stage
was never reached. The earlier successful report usage is not directly comparable.

## Implemented P0/P1

1. **Separate failure types.** Whole and individual claim reviewers select code-generated
   immutable passage IDs instead of retyping a reference passage. Each ID contains source
   key, original text character offset and hash prefix; the internal index checks the
   actual original slice and full SHA-256. Gap markers are never crossed. Only IDs
   contained in the actual reviewer input are accepted. No fuzzy matching, silent
   citation substitution or waiving of missing evidence. Whole review checks every section
   and all six sources; separate complete sentence/row audit and numeric checks remain.
2. **Isolated reviewer response recovery.** Unknown IDs, wrong source associations,
   missing/duplicate review IDs and incomplete review JSON get at most one reviewer-only
   retry with a controlled error code, field and source key. A claim-batch retry does not
   rerun the whole review or preceding batches. Semantic rejection (e.g. unsupported
   statistic or causal claim) and exhausted review-response retry both block publication;
   the outer writer loop no longer creates an unrelated full draft for these failures.
   The failing stage logs the type and available field/source identifiers. Unrecognized
   failures remain fail-closed.
3. **Evidence plan before writing.** Plan all 11 section roles and bilingual paraphrase
   with original passage IDs, six verified sources and a firsthand case. One compact
   original view, at most one full indexed-view retry if plan is insufficient or invalid.
   Full retrieved original text is still supplied in the writer packet; planning is not
   proof and must not be used as factual evidence. Plans and qualified sources are
   reused within the run, including structure-only writer retries. Neither topic
   selection nor the source eligibility gate is relaxed.
4. **Trim writing/repair input.** The writer receives the selected topic lock, style
   guide, evidence plan and exact originals, not the full topic database. Topic selection
   still uses the full database. Search summaries, scope and redundant non-bibliographic
   metadata are omitted from the writer view. Existing deep-dive repair receives only
   originals cited by the affected sections, preserving source keys and surrounding
   paragraphs. Existing length, depth, quotation, section counts and PDF format unchanged.
5. **Accounting and publication.** The evidence-plan stage is metered separately and
   included in new verification totals. Logs compare mean recorded input per writing
   and repair response to failed-run references (92,061 first writing request,
   20,721.4 mean repair request; provisional targets 45,000 and 8,000).
   New manifests retain passage ID/offsets and existing full passage/assertion hashes;
   the gate verifies ID/hash/offset format, required section/source coverage, all claims
   and artifact hashes. No original passages are written into public evidence.
   Legacy manifests without the new version marker remain readable.

## Matched synthetic payload measurement (not billed usage)

Run locally, with optional `tiktoken` (not a production dependency):

    python scripts/benchmark_writer_payload.py --baseline ff9bfa8f70e2b99a4c8483d7269efb39164cdc52

`o200k_base`, actual current 147,811-character topic database (49,982 tokens), same
six synthetic original texts (13,800–22,800 characters each), same selected topic.
Input payload only; no request, no actual source suitability test. System prompts,
schemas, outputs, retries and final review usage are not counted.

| Matched measure | Old | P0/P1 | Difference |
|---|---:|---:|---:|
| Writer user payload | 82,552 | 33,471 | −59.5% |
| Writer + compact planning user payload | 82,552 | 43,569 | −47.2% |
| Existing repair original-document component, two cited sources | 19,973 | 5,166 | −74.1% |

Compact planning adds 10,098 tokens in this fixture, an actual cost to include in
comparisons. Full fallback planning would add a further 36,608 input tokens in this
fixture and could substantially reduce savings. Real writing/repair input targets,
total-run target (50% vs failed run), and quality are not established by this test.
Final review includes all retrieved originals, so its measured cost may increase due
to passage ID overhead; assess observed complete successful runs separately.

## Test and next decisions

Offline tests inject unknown and wrong-source passage IDs, missing claim IDs, bad
numbers, incorrect direct-case plan, missing plan fields, index tampering, exhausted
review retries and semantic rejection. Tests exercise the generation entry point
to verify that blocked evidence does not call full writer again or publish;
legacy publication integrity and formatting tests remain.

P2: group drafting with shared outline, localized substantive claim/paragraph repair,
dependent summary/table/case revalidation, and missing-output group recovery.
P3: durable checkpoint and cumulative budget/call limits across stages. P0/P1 does
not implement durable restart or automatic substantive repair; a failed report remains
unpublished. P4: only an authorized real API trial on a nonproduction branch, compare
actual stage usage and end-to-end completion/claim coverage against like-for-like
successful reports. Independent post-publication source audits remain separate.

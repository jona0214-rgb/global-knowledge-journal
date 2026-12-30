# Source usage: closed reference slots and same-call planning (2026-12-30)

## Incident

Isolated workflow run 52688382011 restored and revalidated 8/8 originals,
selected 6 (1 direct case), and planned 12/12 outline fields. Only 5 originals
were linked. Two targeted source-usage responses for source_5 failed with the
generic source_usage_invalid code. API usage: 12,620 evidence-plan tokens +
6,340 source-usage tokens = 18,960. Writing, review, and publication were not
reached. The raw responses were not retained, so array length, empty purpose,
or other malformed data cannot be confirmed as the actual offending field.

## Changes

* First outline call also returns a per-source usage proposal covering all six
  selected originals. Existing valid field anchors have priority; only missing
  sources can receive same-call usage hints. Each hint is resolved against the
  actual request-local original aliases and subsequently the immutable index.
  The hints are not independently verified factual conclusions.
* Use/attach/append branches have a mandatory required_ref and three nullable
  optional_ref_N fields, scoped to the given source. A not_suitable/unusable
  branch can decline a source without inventing evidence. No array cardinality
  mismatch is possible in a schema-conforming response. Duplicate real aliases
  are deduplicated; unknown, wrong-source or absent mandatory IDs are rejected.
* Invalid outputs get reason-specific codes (missing row, wrong decision,
  missing slots, invalid field, blank purpose, unknown ID, wrong source, old
  array and overflow, malformed JSON). Retain valid sibling rows. Retry only
  missing sources with expanded original context. Only explicit, nonempty
  not_suitable (not a format error) allows a previously qualified context
  replacement; no new search, direct case or quotation reassignment, or
  fabricated proof. At most two targeted usage calls remain.
* Adjacent output contracts audited: outline permits 0–8 references, where 0 is
  an explicitly unplanned allowed gap rather than evidence; supported claims
  require at least one reference while structural nonclaims require zero.
  Writer/paragraph-repair hints already have bounded arrays and update/clear
  routes only with validated aliases. Whole-review approval requires nonempty
  proof per actual field/source pair. Its arrays deliberately remain capable
  of empty values for a rejected verdict; no forced evidence on rejections.
  Final semantic review and the independent claim gate remain mandatory.

## Verification

No paid API call in implementation/reproduction. Tests distinguish synthetic
contract success from genuine AI evidence adjudication. Same-call hints are
checked in a 5/6-to-6/6 replay with the real entry points; malformed hints never
erase valid field anchors or pass merely because an original was available.
Existing source qualification, six-source/directed case requirement, 80%
outline policy, publication gate, budget and historical outputs are unchanged.
A small separately authorized live planning-only probe is recommended before
another full report trial.

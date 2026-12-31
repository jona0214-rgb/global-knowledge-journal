# Evidence outline / source usage reconciliation (2026-12-31)

## Observed full API trial

Run 52804904434: 8/8 original documents revalidated, six selected (direct case present),
12/12 outline fields decoded, all six same-call source usage hints decoded.
Only three distinct sources were linked to the outline. The four-source outline gate
ran before the usage hints could be consumed. The bounded replan still covered
three sources; generation stopped before drafting (2 calls, 51,237 tokens).
No draft was available. The raw model response was not retained.

## Change

- Keep six distinct verified originals, 10/12 outline minimum, four distinct
  outline sources, mandatory direct case and quotation unchanged.
- If outline field coverage is sufficient but source coverage is not, use only
  already-decoded same-call usage hints. Resolve exact supplied passage IDs,
  same document, existing valid general field, nonblank purpose. Append the
  complete deduplicated set only within the eight-anchor cap; never replace
  anchors, change focus, create an unplanned field, or alter case/quotation.
- Stop at the existing minimum four sources. Preserve the linked hint's
  source-specific purpose for the writer. All six still require usage planning
  and independent final claim/semantic verification. Valid IDs are routing
  evidence, not factual approval; the writer cannot force weak citations.
- Log original and resulting outline counts, linked field and deferred reason
  by source key (no raw source content). If insufficient, retain the one
  targeted partial replan and fail closed. Separate source collection gate
  codes, missing mandatory fields, field coverage, explicit not-suitable
  usage and unresolved linkage. Record planning as the failure phase even
  without source recovery enabled.
- Real subject-specific source scarcity may merit a separate policy review
  based on future observations. No count threshold or quality relaxation here.

## Verification

Synthetic reproduction matches the observed counts, not the actual AI text.
Test one-call outline + usage integration, unknown/wrong-source/unshown IDs,
unplanned/forbidden fields, mandatory coverage, cap, duplicate, immutability,
explicit unusable sources, second-call exhaustion and operation log stage.
Run existing Python/frontend/data/graph checks. A further small paid API
trial is a distinct step; no automatic publication or main merge.

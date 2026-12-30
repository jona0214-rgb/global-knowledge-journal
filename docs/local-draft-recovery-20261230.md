# Local draft recovery after scheduled run #320

2026-12-30. Development/test only. No paid model tests, schedule changes, or historical report changes.

The first scheduled run with PR #29 passed source acquisition (9 qualified, 6 selected, A direct case) and planning (12/12). It failed quotation language/translation structure, rewrote the draft, repaired 15 deep-dive slots, then blocked at whole review (source mismatch and substantive evidence rejection). Logged 291,422 tokens, including 56,220 for the second writer call and 41,225 for the second whole review. Neither claim review nor rendering ran.

## Policy and implementation

- P0: Repair the quotation object against its existing verified source; keep the body and source identities immutable. One repair for a structure error, validated by the existing language/source validators. Repair cannot silently approve a claim or replace an unverified source.
- P0: Whole-review anchors are objects keyed by actual section ID and its actual cited source key. Each source has a closed enum of original passage aliases. Rejections use code-owned paragraph/row groups. Invalid IDs still fail closed; no source can be inserted by the reviewer.
- P1: Repair at most six exact text slots per call; at most two local semantic repair rounds. The original title, bibliographies, source assignments and unaffected fields are unchanged. Unsupported details must be removed or qualified, not invented. Unlocalized, immutable or structurally invalid changes block publication. Repeat whole review on the updated draft and complete the independent claim audit before render. A successful previous claim audit may be reused only within the same execution when its exact unit, full group, context, source bindings and original packet are unchanged; otherwise recheck. Final coverage/hash checks are unchanged.
- P1: Keep 15 deep-dive paragraphs (three per subsection), 180 characters as target. At most three length-only paragraphs may be 144–179 characters; duplicates, instruction leaks, required sections and total body length are still checked. No relaxation of facts, references, translations or final proof.
- P2: Model writing input uses exact code-indexed original passages from the plan, neighboring context and the compact original view of all six sources. Full originals remain in memory and are independently reviewed. The writer must not infer extraction gaps. Only affected original sources are sent for local repairs. New API usage stages identify quotation/claim repair separately.

## Acceptance criteria

Reproduce the quotation-only error, mismatched source alias, unsupported numeric claim, local patch isolation, exact unchanged audit reuse, maximum retry bounds, and 12/15 length rule without live API. Confirm six verified original identities, selection and cache policy unchanged. Run the entire Python/frontend suite and repository/graph checks. A live API validation is a separate step: log calls/tokens by stage, compare like-for-like through whole review, and separately measure the previously unreached claim review. The 25–35% token reduction target is not a measured outcome. Source qualification policy fingerprint is unchanged across this branch; live original reread is still required for cache restoration.

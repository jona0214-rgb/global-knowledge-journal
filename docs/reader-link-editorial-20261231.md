# Exact quantity reference linkage and reader-language improvements

Development only; no previously issued reports, source policy, publication schedule, or main branch changed.

## P0: one explicit choice, code-owned original anchor

The 02:10 KST four-request study context trial repaired six representative slots and correctly judged all six positive/negative controls. One of nine rewritten claims failed with quality_quantity_ref_not_selected. The reviewer selected a code-issued occurrence but omitted its exact passage from the separate reference list. That failure is not itself proof the claim was true. Preserve independent semantic match and all required metric/time/status checks.

In decode_quality, when a reviewer has explicitly selected an approved occurrence, the code resolves the exact existing passage linked to that original-source-only card. It may add an omitted passage only within an already explicitly selected source and only from the exact allowed passage/card. Do not guess missing IDs, accept an unrelated source, synthesize a passage or override a semantic revise. Cap total exact anchors at eight; original scope and original metric binding still checked. Previously missing refs not implied by a selected occurrence are still rejected. Every added anchor goes through validate_claim_batch and is present in audit/manifest with exact original coordinates and hashes. Record safe occurrence/passage IDs and why a reference was added or blocked; no model prose or raw source text in logs.

This removes a duplicated wire requirement, not a factual acceptance standard. If the chosen date or metric belongs to another event, the independent semantic reviewer must reject; the code does not infer truth from a matching numeric literal.

## P1/P2: reader quality without lowering technical detail

- Supplement paragraph-level overlap with per-sentence comparisons of adjacent deep-dive paragraphs; a longer paragraph must not hide a repeated opening sentence. Similarity is an advisory cue, not semantic error or a hard block.
- Preserve the source-bound glossary and accept new editorial-repair glossary choices only when the original term is literally in its selected verified document. Merge valid entries rather than erasing the writer's glossary. Use Korean name (original) in headers that need to be understandable independently.
- Reviewed spelling entries for the two actual study reaches and the valley floor, scoped to exact original text. Correct only the observed unambiguous typo already reproduced (습지고 기능), before proof creation, excluding original quotations and bibliographic material. Other awkward phrases/doubled words are advisory; preserve technical meaning through source review.
- Keep brief glossary definitions and concrete contextual explanations in body; case description progresses from problem/target to intervention and comparison; titles/headers explicitly distinguish study groups. The advisory editing call remains one bounded production call, not a full rewrite. Independent review and final token reserve remain active.

Actual prior trial diagnostics, no model: paragraph candidate 0 but sentence-level candidate 1 (opening repeats the previous paragraph); language advisory candidates in three slots; typo correction one slot. New checks and old exact-source scenario tests are no-paid mock/reproduction only. Actual effectiveness on future generated prose, and actual AI semantic performance of the new wire form, require a separately authorized API test.

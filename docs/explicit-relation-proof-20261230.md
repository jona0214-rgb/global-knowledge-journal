# P1: explicit definitions, targets, methods and result distinctions

The previous restricted live trial incorrectly passed a Korean statement
defining Stage 0 as a specific implementation method. The original
[study](https://www.mdpi.com/2073-445X/15/3/500) explicitly distinguished the
restoration target from methods used to attain it. P0 numerical clause-ID
binding succeeded in a separate one-call live trial and is unchanged here.

## Approach

- Extract narrow, explicit copular role cues with subject, role (target,
  method, concept, observed result, predicted/estimated result) and polarity
  (affirmed/negated) from actual indexed original sentences. Keep exact
  source IDs, offsets and hashes. Match only an explicit whole source
  subject or a whole bilingual/factual name, not generic keywords or a
  subject substring. English and Korean patterns prioritize precision.
- Offer source-only role cues to the existing writer call. In final review,
  include any matching original sentence in the packet and show its
  subject/role/polarity with code-owned source reference aliases.
- When a report asserts the opposite of an explicit same-subject original
  relation in its selected/sole allowed source, block a false pass
  deterministically as claim_relation_contradiction. The model is still
  allowed to independently pass/revise; no new brittle output fields,
  string-copying or additional API call.
- Different subjects, ambiguous or absent relation cues, and genuinely
  attributed or competing definitions remain under existing independent
  semantic review. Never infer contradiction from keyword proximity or
  the mere assertion of another role. Record exact relation proof when
  supported by selected original, otherwise record semantic_only.
- Publication proof v5 binds the report cue, polarity, original sentence/
  cue coordinates and hashes to the selected source. Logs count explicit
  bindings and semantic-only cases. No raw source strings in the manifest.
- The existing P0 measurement decoder, source-only schema, source quality,
  cache fingerprint, six-source and direct-case requirements remain intact.

## Test

Unit tests across definition/goal/method, actual vs predicted result,
bilingual subject identity, Korean negation, competing sources, unrelated
concepts and stale proofs; no paid requests. Real original replay of the
prior 11 cases and an adversarial model PASS for the known wrong Stage 0
method claim, plus the corresponding correct target/not-method positive.
This is a deterministic structural regression, not a claim that a live
model has already improved. Next live test must be separately authorized.

# Original-source qualification v2 (P0–P2)

## Baseline and goal

Actual run #318 (2026-12-29): 12 search candidates, 9 readable originals,
7 model-accepted rows failed the combined deterministic title/publisher/scope/
anchor/**case** gate; 2 had missing or duplicated decisions. Two expanded
rows also lacked unambiguous decisions. No original qualified, no writing or
publication occurred. The combined error does not establish which of the
seven was a genuinely suitable source. Initial assessment 18,834 input
tokens; expanded assessment 20,868; total 39,702. The goal is fewer avoidable
false rejections without admitting unverified originals.

## P0 — Source and passage references

- Build the code-owned PassageIndex from full, independently retrieved
  originals (45–240-character contiguous spans, no extraction gaps). Use
  compact short request aliases such as q2p31 mapped to immutable exact
  source/offset/digest IDs. The assessor selects aliases; it never copies
  quotes or supplies offsets. Validate alias exists, belongs to that source,
  was shown, and matches exact current original slice/digest. Cache persists
  original anchor offsets and digest, never copied passage text.
- Fixed document ID map (source_1, source_2, etc.) with required property for
  each requested document, additionalProperties:false and shared schema
  definition. Detect missing/extra/duplicate/invalid decisions deterministically.
  Duplicate JSON key invalidates the affected row, not unrelated valid rows.
  Correct by ID, not by shifting array indexes.
- Controlled distinct rejection codes: identity/title conflict, DOI status,
  original digest, scope, unidentified publisher, publisher proof, missing,
  unseen or cross-source passage ID, and case-role/anchor problems. No raw
  assessment response stored on source-assessment parse error; logs only
  controlled reasons and counts.

## P1 — Independent eligibility and case-role decision

- Independently retrieved bibliographic title takes precedence over a search
  label. Strong conflicting publisher citation title / Crossref title fails
  closed; no title may be invented from search snippets. In absence of
  bibliographic title, only a title found in actual original text qualifies.
- Publisher locked to publisher-supplied journal/institution/site metadata or
  Crossref identity. If absent, assessor must name original-language publisher
  supported by an actual shown passage (exact normalized mention), not infer
  from a domain. Accept trusted and relevant original with factual scope and
  exact core passage.
- Case role is independent: optional additional case-specific original
  passage must document actual same identifiable event, name, origin and
  valid A/B type. Missing/invalid case role or case passage retains verified
  core as **context only**, with separate case issue; no automatic promotion
  or assumed event. Case retry upgrades only compatible previously verified
  core, never discards it. Existing six-source / A or independently
  corroborated B pair requirement, numeric/causal original evidence rules,
  evidence plan, whole/claim review and publication gate remain unchanged.

## P2 — Controlled recovery, usage

- Compact 4,800 **passage characters** max/document plus bounded metadata;
  complete extracted original retained separately. Only one targeted recovery
  assessment per generation run; maximum four unresolved documents and
  12,000 total passage characters in recovery; at most two documents receive
  up to 1,800 additional characters (new relevant exact passages rather than
  entire originals). Code skips recovery if current eligible count and
  verified case are sufficient; semantic rejection is not retried.
- Malformed or missing decisions include full-view documents; resend only
  same compact excerpts and requested document IDs. Genuine excerpt
  insufficiency receives targeted unseen passages. Stop with honest failure
  if evidence is insufficient after bounded recovery; keep already verified
  decisions/checkpoints. No added hosted searches, 36 total retrieval cap.
- Log payload bytes, actual token count, remaining failures, recovered
  decisions, expansion count and extra chars. Targets (not measured):
  initial assessment ~20k and including recovery <=25k tokens for comparable
  9–10-document input. No quality relaxation to meet a token KPI. Cache policy
  fingerprint includes both qualification and shared passage-index code.

## Acceptance and limitations

Structural fixtures check exact IDs, missing/duplicate/unseen/wrong source,
metadata identity, unsupported publisher, role/anchor segregation, six+case
requirement, cache coordinates, compact-only correction, recovery caps,
metadata-only malformed response, and no recovery when complete. Ten
category synthetic fixtures exercise source/ID isolation and wrong-source
rejections. These tests use controlled semantic labels, not live API/model
judgments; actual editorial recall/precision and production token reductions
must be observed later with independently reviewed real originals across
the category rotation. No historical reports are changed.

## 2026-12-29 follow-up: separate source identity

The operating #319 publisher mismatch was traced to missing masthead/footers or selecting a non-identity body passage. The successor identity policy captures explicit publisher/operating entity, copyright organization, corroborated site label, and title-bound structured metadata separately from claim passages. See [document identity policy](document-identity-policy.md). Cache schema v4 binds the verified identity proof and revalidates it on retrieval. The initial fixed document/passage IDs and recovery caps remain unchanged.

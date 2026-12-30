# Quality first: evidence repair and exact source scope (2026-12-30)

## Incident and objective

Isolated run 52692669305 generated an 8-page private draft using all six selected
originals. 130 factual units had proof, 36 were accepted nonclaims, and 26 were
unresolved. After local semantic repairs a Deep Dive paragraph became 127
characters and the structural 180-character target blocked re-review even
though the API budget (382,064 of 800,000 tokens) was not exhausted.
Manual original review also found that active riparian area was inaccurately
described as vegetation/wetland area; two years and a 2.5-fold increase actually
occur in the Whychus Creek paper. Kissimmee River was described using Prime Hook
alone in the current-state section. A regional conference abstract was
overgeneralized. The source and claim standards must not be sacrificed to fill
paragraphs or correct a routing omission.

## P0 implementation

1. After initial strict structural acceptance, record the original structure.
   Only Deep Dive paragraphs actually shortened by semantic repair can use
   the ordinary 80-character floor instead of the 180-character target.
   Recheck duplicate text, instruction leakage, required section/paragraph
   structure, other format requirements, factual and original-source coverage.
   A concise, structurally accepted paragraph is **not** an approved fact.
   The final whole and individual claim gates are unchanged.
2. In the existing evidence-plan and missing-source usage responses, add
   source-local nullable original ID fields for subject/scope, period, method,
   observed outcome, limitation, general context and current status.
   Code resolves each exact ID and keeps the original windows. Expand views
   with up to six cue-selected real passages per document to expose limitations
   and methods. Missing/malformed facets stay null, not generated facts.
   Source replacements invalidate old cards by URL and immutable passage ID.
   The writer sees original passages, evidence type (including conference
   abstracts), and cards as navigation only, with explicit scope/method/
   comparison/dated-status and observed-versus-expected instructions.
3. Optional specific named-subject labels require a copied literal name in
   both the original title and the selected subject passage. Korean spelling is
   a routing hint, not proof. A missing declared source may be added as a
   candidate in ordinary sections only. The independent whole/claim checks
   remain mandatory. If a factual unit names a registered subject but every
   cited original lacks that subject, reject even a model's supported verdict
   with claim_named_source_mismatch. Wrong-source repair can add an existing
   verified original in non-case sections. No changes to direct case/quotation,
   no auto-approval from a matching title or a numerical token.
4. Exact multilingual typed quantities distinguish calendar year, duration,
   fold, percent, and common explicit units. Normalize two years / 2년,
   2.5-fold / 2.5배, and explicit ka / Korean ten-thousand-year expressions.
   No percent-to-fold substitution, arbitrary conversions, or rounding.
   Evidence must contain matching original quantities; individual review must
   still confirm the measured object, comparison, subject, and limitation.
   Numeric reselection uses the same matching requirement.

## Verification and scope

Run full offline regression and a no-API replay using the exact revalidated
checkpoint. The 127-char regression uses synthetic replacement text of the
observed length (the actual post-repair paragraph was not retained). Real
source passages are used for the numeric equivalent and named-project
routing reproduction; mocked verdicts prove format/code behavior, not
factual adjudication. Existing qualification fingerprint, six-source/direct
case requirements, public outputs and production API budget are unchanged.
A separately authorized quality-first actual API run is still required.
P1 editorial/visual changes and token optimization are deferred.

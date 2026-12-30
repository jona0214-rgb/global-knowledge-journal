# Final quality gate after the first successful end-to-end trial

Run 52697979282 generated a validated 8-page local report (198/198 audit units,
161 supported facts and 37 nonclaims), but reading the actual private PDF
exposed four English body paragraphs, four raw passage-alias cells, a mixed
English/Korean named project linked to the wrong source, and a mistranslated
numerical variable. All four English paragraphs were modified by the factual
repair phase, not the initial writer. The live name cards had zero accepted
names although the selected projects' original titles existed.

## Changes

* Explicit Korean prose contract at writing, semantic repair, missing-source
  repair, and Deep Dive length repair, plus deterministic editorial pre-review
  and pre-render guards. Reject English-only/English-dominant explanatory
  prose, keep verified source titles/author names/original quotation and
  short technical terms. Repair only impacted groups; failed repair rows are
  not applied. Raw internal IDs are not reader text.
* Remove only a wholly redundant evidence column whose cells are all short
  runtime passage IDs before verifying text. Do not remove genuine table data,
  named paper titles, or actual scientific identifiers (e.g. p53). Verified
  source-number rendering remains code-owned.
* When a named case was not proposed by the model, extract conservative
  literal title names and verify them in any exact original passage, not only
  the optional subject facet. Korean translations are optional routing hints;
  mixed forms like Kissimmee 강 are generated from the exact title name plus
  the geographic suffix. Non-owner sources must support the named entity in
  their actual selected evidence, not merely mention it somewhere else.
* Source scopes are reconciled from actual independently verified per-unit
  citations, not the writer's guesses. Remove only excess section bindings
  with no claim evidence, maintain six-source and same-case coverage, update
  exact code-only usage notes and filter excess whole-review anchors.
* After ordinary claim approval, a separate high-risk semantic audit requires
  exact source aliases and explicit match checks for topic scope, measured
  object/value, date/comparator, observed versus expected status, and
  translation. Required dimensions cannot be declared not applicable.
  For quantitative/date/status checks the reviewer selects literal Korean
  and original phrases; code verifies they actually occur in the claim and
  selected original anchors. Publish only their hashes and verified
  passage IDs, not the quoted original text. A negative verdict triggers
  targeted repair, a malformed verdict is retried with expanded exact
  context and cannot silently pass. Prior approvals do not replace this
  extra audit. Cache only unchanged exact claims, scope and source proofs.
* New API outputs carry a final-quality manifest checked before rendering
  and when verifying artifacts. Historic manifests remain compatible.
  Existing source qualification fingerprint, direct-case and six-source
  requirements, and prior production budget stay unchanged.

## Test scope

Actual private PDF replay locally (4/4 English paragraphs and 4/4 raw alias
cells detected; exact redundant ID column removed), without committing or
uploading the private PDF. Synthetic tests protect legitimate names,
identifiers, exact bindings, scope reconciliation and the actual final
review entry point. A separate exact-original replay reuses the existing
trusted checkpoint; the semantic negative verdict is mocked, not live
independent adjudication. No paid API calls in this development stage.

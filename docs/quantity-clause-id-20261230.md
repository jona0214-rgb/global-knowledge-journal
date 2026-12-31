# Simplified measurement clause selection (P0)

Live run 52721764112 returned 14/14 measurement rows but accepted none.
All failures were recorded as a single measurement_unbound error; the exact
field responsible is unknown. The final schema therefore forced seven rows
to revise and the 7/11 overall result was not equivalent to an independent
11-case semantic validation. The Stage 0 definition/method error is separate.

## Design

- The code already knows each typed occurrence, exact numeric clause, offset
  and digest. It now issues short clause aliases scoped to each occurrence
  (c0: its numeric clause; c1 and later: neighboring original clauses).
- The source-only model chooses the occurrence and one allowed metric clause
  alias, rather than reproducing any source string. Non-temporal metric
  choices are constrained to c0. A temporal preface can choose a separate
  event clause only in the same originally indexed sentence. The code
  supplies the actual date clause itself as the time proof. A date-only
  preface without the event is not a valid event binding.
- Context/time/comparator IDs are optional. Missing fields remain unknown.
  Invalid optional IDs are discarded and logged by field; valid numeric
  evidence is retained, but missing conditions may not be asserted unless an
  independent review establishes them from selected original evidence.
  Korean label and status are semantic hints, not exact source text. A
  genuinely unknown status is not a reason to reject the original clause.
- The final independent reviewer still compares each actual report claim
  against the exact bound numeric/metric clause and checks the actual
  original when a time, comparator, condition, result status or translation
  is asserted. The v4 proof records stable clause IDs, exact original
  coordinates and hashes rather than model-written source text.
- Diagnostics separate candidate count, approved, rejected, skipped,
  retained-with-warning, field/reason and occurrence identifiers;
  they do not publish raw model output or original excerpts.

Source reliability, six-source/case criteria, source cache fingerprint and
independent claim audit are unchanged. Untyped scalar numbers and ordinary
text still follow the existing independent claim validation. No decrease in
source quality requirements.

## Release sequence

1. Unit/integration regression and actual read-only original replay.
2. One approved source-only API call using the same prior originals and
   14 numeric candidates. Establish the four required measurement/event
   bindings, not mandatory 14/14 coverage.
3. The separate non-quantitative P1 (definition/target/method/status relation)
   follows P0 live verification; evaluate all eleven final cases with a
   genuine chance to pass and reject, not forced revise due to missing cards.
4. Full private report trial only after the targeted checks are complete.

This development branch does not generate or publish a report and contains
no live paid workflow.

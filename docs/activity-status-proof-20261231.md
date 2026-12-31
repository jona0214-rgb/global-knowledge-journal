# Named activity state verification

The previous two-call live trial (52889713038) reached 13/14. The model
selected pass for all fourteen claims; deterministic proof blocked six,
but a completed restoration was incorrectly described as ongoing.
The selected original was correct, but a selected passage ID alone
does not prove a status predicate.

## Scope
- Derive original-only activity-state cards from explicitly named
  original status labels and direct named predicates. Store source,
  exact span/offset/hash, named owner, activity phase, status, explicit
  event year if available, and page retrieval date for a status label.
  This is a routing hint and contradiction gate, not semantic approval.
- Separate construction/restoration intervention, operation, follow-up
  monitoring/management, research, recruitment, development, policy
  adoption/implementation, and generic project. Avoid mapping a generic
  project status to an unconfirmed specific phase.
- For an explicit same-owner/same-phase ongoing/planned assertion,
  reject a compatible-date original that explicitly marks that phase
  completed or cancelled. The code reviews actual selected originals,
  including their retained status passages even if an AI picks a
  different passage in the same source. Do not veto from an unrelated
  candidate source. Ambiguity, negation, complex subphases, distinct
  activity, conflicting evidence and earlier historical dates stay
  with independent semantic review; they are not automatically approved.
- Route exact status passages to writing/review. An exact matching
  card in an already selected same source can add its code-owned
  original reference after an independent positive AI verdict.
  Include report and original span hashes in the final quality record.
  No additional model call or new mandatory free-text field.
- Use the same source qualification, cache fingerprint, publication
  gate and per-run token/time ceilings. No historical report changes.

## Testing
- Synthetic construction/operation, research/recruitment, policy
  adoption/implementation, distinct project and historical status
  controls. False model pass, exact proof and table state regressions.
- Prior wetland source replay is ONLY a regression. The user's next
  and following full report generation trials should rotate to other
  topics rather than continue regenerating the wetland report.
- Real model status selection and other-topic full generation are
  deferred to explicitly authorized API tests.
